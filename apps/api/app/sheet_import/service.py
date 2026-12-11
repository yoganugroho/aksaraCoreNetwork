"""Past issues from a sheet (CSV or XLSX): a preview, then the import, all
or nothing. Issues and articles are written by publishing's import path,
already published with the sheet's dates, as `SHEET_IMPORT` articles (no
DOI deposit). PDFs are added afterwards, per article.
"""

import uuid
from dataclasses import asdict
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.journal import Journal
from app.models.publishing import Article, ArticleText, Issue
from app.models.user import User
from app.publishing import service as publishing
from app.sheet_import.parser import (
    Sheet,
    SheetError,
    SheetIssue,
    SheetUnreadableError,
    parse,
    read_rows,
)
from app.submissions.service import problem


async def _existing(
    db: AsyncSession, journal_id: uuid.UUID, issue: SheetIssue
) -> Issue | None:
    return await db.scalar(
        select(Issue).where(
            Issue.journal_id == journal_id,
            Issue.volume.is_not_distinct_from(issue.fields["volume"]),
            func.lower(Issue.number).is_not_distinct_from(
                issue.fields["number"].lower() if issue.fields["number"] else None
            ),
        )
    )


async def _plan(
    db: AsyncSession, journal_id: uuid.UUID, user: User, data: bytes
) -> tuple[Sheet, list[Issue | None]]:
    """The sheet read and checked against the journal: each issue's existing
    row (or None), and every problem in `sheet.errors`."""
    await publishing.require_publisher(db, journal_id, user)
    journal = await db.get(Journal, journal_id)
    try:
        rows = read_rows(data)
    except SheetUnreadableError as exc:
        raise problem(422, "sheet-unreadable", "Unreadable Sheet", str(exc)) from None
    sheet = parse(rows, journal.primary_language or "en")

    dois = {
        a.fields["doi"].lower(): a.row
        for i in sheet.issues
        for a in i.articles
        if a.fields["doi"]
    }
    if dois:
        taken = (
            await db.execute(
                select(func.lower(Article.doi)).where(
                    func.lower(Article.doi).in_(list(dois))
                )
            )
        ).scalars()
        for doi in taken:
            sheet.errors.append(
                SheetError(dois[doi], "doi", "Another article already has this DOI")
            )

    existing: list[Issue | None] = []
    for issue in sheet.issues:
        found = await _existing(db, journal_id, issue)
        existing.append(found)
        if found is None:
            continue
        try:
            await publishing._imported_issue(db, found)
        except HTTPException:
            sheet.errors.append(
                SheetError(
                    issue.row,
                    "volume",
                    "The journal already has this issue, and it wasn't made by an import",
                )
            )
            continue
        if found.year != issue.fields["year"]:
            sheet.errors.append(
                SheetError(
                    issue.row, "year", f"The journal has this issue in {found.year}"
                )
            )
        titles = set(
            (
                await db.execute(
                    select(func.lower(ArticleText.title))
                    .join(Article, Article.id == ArticleText.article_id)
                    .where(Article.issue_id == found.id)
                )
            ).scalars()
        )
        for a in issue.articles:
            if a.fields["texts"][0]["title"].lower() in titles:
                sheet.errors.append(
                    SheetError(a.row, "title", "This issue already has this article")
                )
    sheet.errors.sort(key=lambda e: e.row)
    return sheet, existing


def _issue_row(issue: SheetIssue, found: Issue | None) -> dict[str, Any]:
    return {
        "row": issue.row,
        "volume": issue.fields["volume"],
        "number": issue.fields["number"],
        "year": issue.fields["year"],
        "title": issue.fields["title"],
        "issue_id": found.id if found else None,
        "articles": len(issue.articles),
    }


async def preview(
    db: AsyncSession, journal_id: uuid.UUID, user: User, data: bytes
) -> dict[str, Any]:
    """What the import would do, and what stops it. Writes nothing."""
    sheet, existing = await _plan(db, journal_id, user, data)
    return {
        "issues": [
            _issue_row(i, f) for i, f in zip(sheet.issues, existing, strict=True)
        ],
        "errors": [asdict(e) for e in sheet.errors],
    }


async def run(
    db: AsyncSession, journal_id: uuid.UUID, user: User, data: bytes
) -> list[uuid.UUID]:
    """Imports the sheet in one transaction; refused while it has errors.
    The issues written, in sheet order."""
    sheet, existing = await _plan(db, journal_id, user, data)
    if sheet.errors:
        exc = problem(
            422,
            "sheet-invalid",
            "Sheet Has Errors",
            "Fix the rows listed and try again",
        )
        exc.detail["rows"] = [asdict(e) for e in sheet.errors]
        raise exc
    written = []
    try:
        for issue, found in zip(sheet.issues, existing, strict=True):
            target = found or await publishing.import_issue(
                db, journal_id, user, issue.fields, issue.published_on
            )
            for a in issue.articles:
                await publishing.import_article(
                    db,
                    target,
                    user,
                    a.fields,
                    a.published_on or issue.published_on,
                    source="SHEET_IMPORT",
                )
            written.append(target.id)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return written
