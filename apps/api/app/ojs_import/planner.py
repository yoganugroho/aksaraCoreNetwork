"""
The dry run (tasks/ojs-import OI4; SPEC-ojs-import R1, R3, R4). Maps the
whole export, compares it with the journal and its earlier import items,
and writes nothing but the run's own row: status, OJS version and report.

Per issue the action is `import`, `existing` (an earlier import made it; its
articles go into it) or `problem`. Per article: `import`, `update` (with the
fields that differ), `unchanged`, `changed_locally` (edited here after its
import: skipped, decision 2) or `problem`. Problems block the confirm;
warnings don't. Import items missing from this export are listed, and
nothing happens to them (R4).
"""

from __future__ import annotations

import uuid
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.files.types import UPLOAD_RULES
from app.models.file import FileStage
from app.models.journal import Journal
from app.models.ojs_import import ImportItem, ImportRun
from app.models.publishing import Article, Issue
from app.ojs_import.fills import Fills
from app.ojs_import.mapping import map_article, map_issue, not_imported
from app.ojs_import.parser import (
    OjsParseError,
    ParsedArticle,
    ParsedExport,
    parse,
)
from app.publishing import service as publishing
from app.schemas.publishing import ArticleIn, IssueIn

# Over this a galley isn't imported (plan decision 1): the GALLEY upload cap
GALLEY_LIMIT = UPLOAD_RULES[FileStage.GALLEY].max_bytes

# Parser notices that are report warnings, by kind
_NOTICE_WARNINGS = {"non_pdf_galley", "bad_galley"}


def _entry(kind: str, message: str) -> dict[str, str]:
    return {"kind": kind, "message": message}


def _first_error(exc: ValidationError) -> str:
    e = exc.errors()[0]
    where = ".".join(str(p) for p in e["loc"])
    return f"{where}: {e['msg']}" if where else e["msg"]


def ojs_url(base: str | None, a: ParsedArticle) -> str:
    """The article's page on the old OJS site; relative without a base URL."""
    path = f"article/view/{a.url_path or a.ojs_id}"
    return f"{base.rstrip('/')}/{path}" if base else path


class _Plan:
    def __init__(
        self,
        db: AsyncSession,
        journal: Journal,
        base: str | None,
        notices,
        fills: Fills,
    ):
        self.fills = fills
        self.db, self.journal, self.base = db, journal, base
        self.notices: dict[str, list] = {}
        for n in notices:
            self.notices.setdefault(n.ojs_id, []).append(n)
        self.primary = journal.primary_language
        self.languages = {journal.primary_language, *(journal.other_languages or [])}
        self.items: dict[tuple[str, str], ImportItem] = {}
        self.seen: set[tuple[str, str]] = set()
        self.dois: Counter[str] = Counter()

    async def load(self, export: ParsedExport) -> None:
        found = await self.db.execute(
            select(ImportItem).where(ImportItem.journal_id == self.journal.id)
        )
        self.items = {(i.ojs_type, i.ojs_id): i for i in found.scalars()}
        for issue in export.issues:
            for a in issue.articles:
                if a.doi:
                    self.dois[a.doi.lower()] += 1

    async def issue(self, parsed) -> dict[str, Any]:
        mapped = map_issue(parsed, self.primary)
        self.seen.add(("ISSUE", parsed.ojs_id))
        out: dict[str, Any] = {
            "ojs_id": parsed.ojs_id,
            **{k: mapped.fields[k] for k in ("volume", "number", "year", "title")},
            "published_at": str(mapped.published_at) if mapped.published_at else None,
            "action": "import",
            "problems": [],
            "warnings": [_entry(n.kind, n.message) for n in mapped.notices],
        }
        item = self.items.get(("ISSUE", parsed.ojs_id))
        if item is not None:
            out["action"], out["issue_id"] = "existing", str(item.issue_id)
        else:
            try:
                IssueIn(**mapped.fields)
            except ValidationError as exc:
                out["problems"].append(_entry("invalid", _first_error(exc)))
            clash = await self.db.scalar(
                select(Issue.id).where(
                    Issue.journal_id == self.journal.id,
                    Issue.volume.is_not_distinct_from(mapped.fields["volume"]),
                    Issue.number.is_not_distinct_from(mapped.fields["number"]),
                )
            )
            if clash is not None:
                out["problems"].append(
                    _entry(
                        "issue_exists",
                        "The journal already has an issue with this volume and"
                        " number that no import made.",
                    )
                )
        if out["problems"]:
            out["action"] = "problem"
        out["articles"] = [await self.article(a) for a in parsed.articles]
        return out

    async def article(self, a: ParsedArticle) -> dict[str, Any]:
        mapped = map_article(a, self.primary)
        filled = self.fills.apply(mapped, a.ojs_id)
        f = mapped.fields
        self.seen.add(("ARTICLE", a.ojs_id))
        title = next((t["title"] for t in f["texts"] if t["title"]), None)
        out: dict[str, Any] = {
            "ojs_id": a.ojs_id,
            "title": title,
            "doi": f["doi"],
            "published_at": str(mapped.published_at) if mapped.published_at else None,
            "ojs_url": ojs_url(self.base, a),
            "action": "import",
            "filled": filled,
            "problems": [],
            "warnings": [],
        }
        warn, problem = out["warnings"].append, out["problems"].append
        if not f["license_url"]:
            warn(_entry("no_license", "No license URL; a fill can add one."))

        others = sorted({t["language"] for t in f["texts"]} - self.languages)
        if others:
            warn(
                _entry(
                    "locale_not_in_journal",
                    f"Texts in {', '.join(others)}, which the journal doesn't"
                    " list; imported anyway.",
                )
            )
        for n in self.notices.get(a.ojs_id, []):
            if n.kind in _NOTICE_WARNINGS:
                warn(_entry("non_pdf_galley", n.message))
        for n in mapped.notices:
            warn(_entry(n.kind, n.message))
        if not a.galleys:
            warn(_entry("no_pdf_galley", "No PDF galley; imported without one."))
        for g in a.galleys:
            if g.size > GALLEY_LIMIT:
                warn(
                    _entry(
                        "galley_too_big",
                        f"{g.file_name} is {g.size // (1024 * 1024)} MB, over the"
                        f" {GALLEY_LIMIT // (1024 * 1024)} MB limit; imported"
                        " without it (upload it by hand).",
                    )
                )

        if not title:
            problem(_entry("no_title", "No title in any language."))
        try:
            ArticleIn(issue_id=uuid.uuid4(), **f)
            valid = True
        except ValidationError as exc:
            valid = False
            if title:
                problem(_entry("invalid", _first_error(exc)))

        item = self.items.get(("ARTICLE", a.ojs_id))
        own = item.article_id if item is not None else None
        if f["doi"]:
            if self.dois[f["doi"].lower()] > 1:
                problem(
                    _entry(
                        "doi_twice",
                        f"DOI {f['doi']} is on more than one article in this export.",
                    )
                )
            taken = await self.db.scalar(
                select(Article.id).where(
                    func.lower(Article.doi) == f["doi"].lower(),
                    Article.id.is_distinct_from(own),
                )
            )
            if taken is not None:
                problem(
                    _entry(
                        "doi_taken",
                        f"DOI {f['doi']} is already on another article here.",
                    )
                )

        if out["problems"]:
            out["action"] = "problem"
        elif item is not None:
            out["article_id"] = str(item.article_id)
            article = await self.db.get(Article, item.article_id)
            if (
                item.imported_updated_at is not None
                and article.updated_at > item.imported_updated_at
            ):
                out["action"] = "changed_locally"
                out["reason"] = (
                    "It was edited here after it was imported, so it is left as it is."
                )
            elif valid:
                changes = await publishing.imported_changes(self.db, article, f)
                out["action"] = "update" if changes else "unchanged"
                if changes:
                    out["changes"] = changes
        return out


async def plan(
    db: AsyncSession,
    journal: Journal,
    export: ParsedExport,
    *,
    ojs_base_url: str | None = None,
    fills: Fills | None = None,
) -> dict[str, Any]:
    """The report for `export` against `journal`, with `fills` applied.
    Reads only."""
    p = _Plan(db, journal, ojs_base_url, export.notices, fills or Fills({}, {}))
    await p.load(export)
    issues = [await p.issue(i) for i in export.issues]
    articles = [a for i in issues for a in i["articles"]]
    problems = sum(len(i["problems"]) for i in issues) + sum(
        len(a["problems"]) for a in articles
    )
    return {
        "format": export.format,
        "version": export.version,
        "ojs_base_url": ojs_base_url,
        "can_confirm": problems == 0 and bool(articles),
        "summary": {
            "issues": dict(Counter(i["action"] for i in issues)),
            "articles": dict(Counter(a["action"] for a in articles)),
            "problems": problems,
        },
        "not_imported": dict(not_imported(export)),
        "issues": issues,
        "missing": [
            {"ojs_type": t, "ojs_id": i}
            for (t, i) in sorted(p.items)
            if (t, i) not in p.seen
        ],
    }


async def dry_run(
    db: AsyncSession,
    run_id: uuid.UUID,
    path: Path,
    *,
    ojs_base_url: str | None = None,
) -> ImportRun:
    """PARSING → READY with the report, or FAILED with the reason. Commits."""
    run = await db.get(ImportRun, run_id)
    if run is None or run.status != "PARSING":
        raise ValueError("Only a run in PARSING is dry-run")
    journal = await db.get(Journal, run.journal_id)
    if ojs_base_url is None:  # given at upload
        ojs_base_url = (run.report or {}).get("ojs_base_url")
    try:
        with parse(path) as export:
            report = await plan(
                db,
                journal,
                export,
                ojs_base_url=ojs_base_url,
                fills=await Fills.load(db, run),
            )
        run.status, run.ojs_version, run.report = "READY", export.version, report
    except OjsParseError as exc:
        run.status, run.report = "FAILED", {"error": str(exc)}
    await db.commit()
    await db.refresh(run)
    return run
