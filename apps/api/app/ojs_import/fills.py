"""
Filling gaps before confirming (tasks/ojs-import OI12; SPEC-ojs-import R8).

While a run is READY the manager can add what the export lacks:

- journal-wide license defaults, each for a range of publication years;
- per article: a license URL, an article type, and an author's affiliation
  string split into separate affiliations.

A fill only fills an empty value (a split replaces just the string it
splits); never an ORCID iD. Each entry keeps who saved it and when. The run
keeps them in `import_runs.fills`; once imported, an article's own fills go
to its import item, so a later export of the same article gets them again,
and a new run starts with the journal's latest license defaults. The dry run,
the import and the field-by-field check all apply them the same way, right
after mapping, so the check expects the filled values.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import problem
from app.models.ojs_import import ImportItem, ImportRun
from app.models.user import User
from app.ojs_import.mapping import MappedArticle
from app.ojs_import.parser import Notice
from app.ojs_import.runs import queue_dry_run
from app.schemas.ojs_import import FillsIn


def _stamp(entry: dict[str, Any], old: list[dict[str, Any]], who: str, now: str):
    """The entry with who and when: kept from an identical earlier one."""
    for o in old:
        if {k: v for k, v in o.items() if k not in ("by", "at")} == entry:
            return {**entry, "by": o["by"], "at": o["at"]}
    return {**entry, "by": who, "at": now}


def stamped(body: FillsIn, old: dict[str, Any], user: User) -> dict[str, Any]:
    """`body` as stored: every entry with who saved it and when."""
    who, now = str(user.id), datetime.now(UTC).isoformat()
    old_articles = old.get("articles") or {}
    articles: dict[str, Any] = {}
    for ojs_id, fill in body.articles.items():
        before = old_articles.get(ojs_id) or {}
        entry: dict[str, Any] = {}
        for field in ("license_url", "article_type"):
            value = getattr(fill, field)
            if value is not None:
                entry[field] = _stamp(
                    {"value": value}, [before.get(field) or {}], who, now
                )
        if fill.affiliations:
            entry["affiliations"] = [
                _stamp(
                    {"author": s.author, "from": s.from_, "into": list(s.into)},
                    before.get("affiliations") or [],
                    who,
                    now,
                )
                for s in fill.affiliations
            ]
        if entry:
            articles[ojs_id] = entry
    return {
        "license_defaults": [
            _stamp(d.model_dump(), old.get("license_defaults") or [], who, now)
            for d in body.license_defaults
        ],
        "articles": articles,
    }


class Fills:
    """The fills that apply to one run: its own, and each imported article's
    from its import item where the run has none for it."""

    def __init__(self, run_fills: dict[str, Any], item_fills: dict[str, dict]):
        self.defaults = list(run_fills.get("license_defaults") or [])
        self.articles = {**item_fills, **(run_fills.get("articles") or {})}

    @classmethod
    async def load(cls, db: AsyncSession, run: ImportRun) -> Fills:
        found = await db.execute(
            select(ImportItem.ojs_id, ImportItem.fills).where(
                ImportItem.journal_id == run.journal_id,
                ImportItem.ojs_type == "ARTICLE",
            )
        )
        return cls(run.fills or {}, {i: f for i, f in found.all() if f})

    def for_article(self, ojs_id: str) -> dict[str, Any]:
        return self.articles.get(ojs_id) or {}

    def apply(self, mapped: MappedArticle, ojs_id: str) -> list[dict[str, Any]]:
        """Fills `mapped` in place. Returns what was filled; a fill that
        found its value already there is added to `mapped.notices`."""
        f, own, filled = mapped.fields, self.for_article(ojs_id), []

        def unused(what: str) -> None:
            mapped.notices.append(
                Notice(
                    "fill_not_used",
                    ojs_id,
                    f"The export has {what}; the fill wasn't used.",
                )
            )

        def put(field: str, value: Any, source: str, entry: dict[str, Any]) -> None:
            filled.append(
                {
                    "field": field,
                    "value": value,
                    "source": source,
                    "by": entry["by"],
                    "at": entry["at"],
                }
            )

        for field in ("license_url", "article_type"):
            entry = own.get(field)
            if entry is None:
                continue
            if f[field]:
                unused(f"a {field.replace('_', ' ')}")
            else:
                f[field] = entry["value"]
                put(field, entry["value"], "article", entry)
        if not f["license_url"] and mapped.published_at is not None:
            year = mapped.published_at.year
            for d in self.defaults:
                if d["from_year"] <= year <= d["to_year"]:
                    f["license_url"] = d["license_url"]
                    put("license_url", d["license_url"], "default", d)
                    break
        for split in own.get("affiliations") or []:
            n = split["author"]
            people = f["contributors"]
            person = people[n - 1] if n <= len(people) else None
            if person is None or [a["name"] for a in person["affiliations"]] != [
                split["from"]
            ]:
                unused(f"no single affiliation {split['from']!r} for author {n}")
                continue
            person["affiliations"] = [
                {"name": x, "ror_id": None} for x in split["into"]
            ]
            put(f"contributors.{n}.affiliations", list(split["into"]), "article", split)
        return filled


async def save(
    db: AsyncSession,
    journal_id: uuid.UUID,
    run_id: uuid.UUID,
    user: User,
    body: FillsIn,
) -> ImportRun:
    """Stores the fills of a READY run, puts it back to PARSING and queues the
    dry run to run again. Commits."""
    run = await db.scalar(
        select(ImportRun).where(ImportRun.id == run_id).with_for_update()
    )
    if run is None or run.journal_id != journal_id:
        raise problem(404, "not-found", "Not Found", "No such import run")
    if run.status != "READY":
        raise problem(
            409,
            "fills-locked",
            "Fills Locked",
            f"Fills are added after the dry run and before confirming; this run is {run.status}",
        )
    known = {
        a["ojs_id"] for i in (run.report or {}).get("issues", []) for a in i["articles"]
    }
    unknown = sorted(set(body.articles) - known)
    if unknown:
        raise problem(
            422,
            "validation",
            "Invalid Request",
            f"Not in this export: {', '.join(unknown)}",
            {"articles": "Unknown article"},
        )
    run.fills = stamped(body, run.fills or {}, user)
    run.status = "PARSING"
    queue_dry_run(db, run.id)
    await db.commit()
    await db.refresh(run)
    return run


async def carried(db: AsyncSession, journal_id: uuid.UUID) -> dict[str, Any]:
    """A new run's starting fills: the license defaults of the journal's
    latest confirmed run."""
    last = await db.scalar(
        select(ImportRun.fills)
        .where(ImportRun.journal_id == journal_id, ImportRun.confirmed_at.is_not(None))
        .order_by(ImportRun.confirmed_at.desc())
        .limit(1)
    )
    defaults = (last or {}).get("license_defaults") or []
    return {"license_defaults": defaults, "articles": {}} if defaults else {}
