"""
The field-by-field check (tasks/ojs-import OI7; SPEC-ojs-import R5, R6).

After an import the export is read again and every mapped field of every
imported article is compared with what publishing's public read view
returns, the data readers and harvesters see. What R2 drops (emails, HTML
galleys, older versions, …) isn't mapped, so it is never a difference. An
article edited here since its import isn't checked: it is meant to differ.

Each item keeps its own result; the run's report gets the totals, the
differences per OJS id, and the DOIs that still lead to the old OJS pages.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.journal import Journal
from app.models.ojs_import import ImportItem, ImportRun
from app.models.publishing import Article, ArticleGalley
from app.ojs_import.fills import Fills
from app.ojs_import.mapping import map_article
from app.ojs_import.parser import ParsedArticle, parse
from app.ojs_import.planner import GALLEY_LIMIT, ojs_url
from app.publishing import public

DOI_NOTE = (
    "The imported DOIs still lead to the old OJS pages. Update them with"
    " “Update DOI links”, and set up redirects from the old addresses below."
)
_SCALARS = (
    "article_type",
    "license_url",
    "doi",
    "first_page",
    "last_page",
    "article_number",
)


def _bare_orcid(url: str | None) -> str | None:
    return url.rsplit("/", 1)[-1] if url else None


def differences(
    expected: dict[str, Any],
    published_on,
    view: dict[str, Any],
    *,
    expects_galley: bool,
    galleys: int,
) -> list[dict[str, Any]]:
    """Expected (mapped) fields against the public view, as a sorted list of
    {field, expected, found}."""
    out: list[dict[str, Any]] = []

    def diff(field: str, want: Any, got: Any) -> None:
        if want != got:
            out.append({"field": field, "expected": want, "found": got})

    for k in _SCALARS:
        diff(k, expected[k], view[k])
    if published_on is not None:
        found = (
            view["published_at"].date().isoformat() if view["published_at"] else None
        )
        diff("published_at", published_on.isoformat(), found)

    texts = {t["language"]: t for t in view["texts"]}
    for t in expected["texts"]:
        got = texts.pop(t["language"], None)
        if got is None:
            diff(f"texts.{t['language']}", "present", None)
            continue
        for k in ("title", "abstract", "keywords"):
            diff(
                f"texts.{t['language']}.{k}",
                t[k] or ([] if k == "keywords" else None),
                got[k],
            )
    for language in texts:
        diff(f"texts.{language}", None, "present")

    people = view["contributors"]
    diff("contributors", len(expected["contributors"]), len(people))
    for n, (want, got) in enumerate(
        zip(expected["contributors"], people, strict=False), 1
    ):
        for k in ("display_name", "given_name", "family_name", "is_corresponding"):
            diff(f"contributors.{n}.{k}", want[k], got[k])
        diff(f"contributors.{n}.orcid", want["orcid_ref"], _bare_orcid(got["orcid"]))
        diff(
            f"contributors.{n}.affiliations",
            [a["name"] for a in want["affiliations"]],
            [a["name"] for a in got["affiliations"]],
        )

    diff("references", expected["references"], [r["raw"] for r in view["references"]])
    if expects_galley and not galleys:
        diff("galley", "a PDF", None)
    return sorted(out, key=lambda d: d["field"])


async def _check_article(
    db: AsyncSession,
    journal: Journal,
    parsed: ParsedArticle,
    item: ImportItem,
    fills: Fills,
) -> list[dict[str, Any]]:
    mapped = map_article(parsed, journal.primary_language)
    fills.apply(mapped, parsed.ojs_id)  # a filled value is expected
    view = await public.article(db, journal.short_name, item.article_id)
    galleys = await db.scalar(
        select(func.count(ArticleGalley.id)).where(
            ArticleGalley.article_id == item.article_id
        )
    )
    return differences(
        mapped.fields,
        mapped.published_at,
        view,
        expects_galley=any(g.size <= GALLEY_LIMIT for g in parsed.galleys),
        galleys=galleys,
    )


async def check_run(db: AsyncSession, run_id: uuid.UUID, path: Path) -> dict[str, Any]:
    """Checks every imported article of the export, stores the results on the
    items and the run's report, commits, and returns the report's `check`."""
    run = await db.get(ImportRun, run_id)
    journal = await db.get(Journal, run.journal_id)
    base = run.report.get("ojs_base_url")
    items = {
        i.ojs_id: i
        for i in (
            await db.execute(
                select(ImportItem).where(
                    ImportItem.journal_id == journal.id,
                    ImportItem.ojs_type == "ARTICLE",
                )
            )
        ).scalars()
    }
    fills = await Fills.load(db, run)
    found: dict[str, list] = {}
    not_checked: list[dict[str, str]] = []
    dois: list[dict[str, str]] = []
    with parse(path) as export:
        for issue in export.issues:
            for parsed in issue.articles:
                item = items.get(parsed.ojs_id)
                if item is None:
                    not_checked.append(
                        {"ojs_id": parsed.ojs_id, "reason": "not imported"}
                    )
                    continue
                if parsed.doi:
                    dois.append(
                        {
                            "ojs_id": parsed.ojs_id,
                            "doi": parsed.doi,
                            "ojs_url": item.ojs_url or ojs_url(base, parsed),
                        }
                    )
                article = await db.get(Article, item.article_id)
                if (
                    item.imported_updated_at is not None
                    and article.updated_at > item.imported_updated_at
                ):
                    not_checked.append(
                        {"ojs_id": parsed.ojs_id, "reason": "changed locally"}
                    )
                    continue
                diffs = await _check_article(db, journal, parsed, item, fills)
                item.check_result = {"differences": diffs}
                found[parsed.ojs_id] = diffs
    result = {
        "checked": len(found),
        "with_differences": sum(1 for d in found.values() if d),
        "differences": {k: d for k, d in found.items() if d},
        "not_checked": not_checked,
    }
    run = await db.get(ImportRun, run_id)
    run.report = {
        **run.report,
        "check": result,
        "dois": {"note": DOI_NOTE, "articles": dois},
    }
    await db.commit()
    return result
