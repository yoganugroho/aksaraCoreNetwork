"""
Confirming a run and importing it (tasks/ojs-import OI6; SPEC-ojs-import R1,
R4, R7).

`confirm` moves a READY run with no problems to IMPORTING.
`run_import` re-reads the export and writes it issue by issue and article by
article through publishing's import path (OI5), each item with its import
item in its own transaction, acting as the manager who confirmed. What to do
with each item is decided again at write time, from the import items, so a
run that stopped halfway is finished by running the file again:

- an issue an earlier import made is reused; a new one is created;
- an article edited here since its import is skipped (decision 2), one
  whose export data changed is updated, the rest are left as they are;
- nothing missing from the export is touched (R4).

A failure stops at that item: the run is FAILED with the item named, and
what was written stays. Then the field-by-field check (OI7) runs, and the
run ends DONE.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import problem
from app.events import Actor, emit
from app.models.journal import Journal
from app.models.ojs_import import ImportItem, ImportRun
from app.models.publishing import Article, Issue
from app.models.user import User
from app.ojs_import.check import check_run
from app.ojs_import.events import RUN_FINISHED
from app.ojs_import.fills import Fills
from app.ojs_import.mapping import map_article, map_issue
from app.ojs_import.parser import ParsedArticle, ParsedIssue, parse
from app.ojs_import.planner import GALLEY_LIMIT, ojs_url
from app.publishing import service as publishing
from app.services.task_queue import enqueue

CHANGED_LOCALLY = "It was edited here after it was imported, so it is left as it is."


# ── Confirming ────────────────────────────────────────────────────────────


async def confirm(
    db: AsyncSession,
    journal_id: uuid.UUID,
    run_id: uuid.UUID,
    user: User,
    *,
    queue: bool = False,
) -> ImportRun:
    """READY with no problems → IMPORTING. The caller has checked that `user`
    manages the journal. `queue` the import too, for the worker; the command
    line runs it itself."""
    run = await db.scalar(
        select(ImportRun).where(ImportRun.id == run_id).with_for_update()
    )
    if run is None or run.journal_id != journal_id:
        raise problem(404, "not-found", "Not Found", "No such import run")
    if run.status != "READY":
        raise problem(
            409,
            "run-not-ready",
            "Run Not Ready",
            f"A run is confirmed once, after its dry run; this one is {run.status}",
        )
    if not run.report.get("can_confirm"):
        raise problem(
            409,
            "run-has-problems",
            "Run Has Problems",
            "The dry run found problems; fix them in OJS and upload the export again",
        )
    run.status = "IMPORTING"
    run.confirmed_by, run.confirmed_at = user.id, datetime.now(UTC)
    if queue:
        from app.workers.import_tasks import run_import as import_task

        enqueue(db, import_task, str(run.id))
    await db.commit()
    await db.refresh(run)
    return run


# ── Importing ─────────────────────────────────────────────────────────────


def _message(exc: Exception) -> str:
    if isinstance(exc, HTTPException) and isinstance(exc.detail, dict):
        return str(exc.detail.get("detail") or exc.detail)
    return f"{type(exc).__name__}: {exc}"


class _Runner:
    def __init__(self, db: AsyncSession, run: ImportRun, journal: Journal):
        # Plain values: rows expire at every commit
        self.db = db
        self.run_id, self.journal_id = run.id, run.journal_id
        self.user_id = run.confirmed_by
        self.base = run.report.get("ojs_base_url")
        self.primary = journal.primary_language
        self.issues: Counter[str] = Counter()
        self.articles: Counter[str] = Counter()
        self.skipped: list[dict[str, str]] = []

    async def user(self) -> User:
        return await self.db.get(User, self.user_id)

    async def item(self, ojs_type: str, ojs_id: str) -> ImportItem | None:
        return await self.db.scalar(
            select(ImportItem).where(
                ImportItem.journal_id == self.journal_id,
                ImportItem.ojs_type == ojs_type,
                ImportItem.ojs_id == ojs_id,
            )
        )

    async def issue(self, parsed: ParsedIssue) -> uuid.UUID:
        item = await self.item("ISSUE", parsed.ojs_id)
        if item is not None:
            self.issues["existing"] += 1
            return item.issue_id
        mapped = map_issue(parsed, self.primary)
        issue = await publishing.import_issue(
            self.db,
            self.journal_id,
            await self.user(),
            mapped.fields,
            mapped.published_at,
        )
        issue_id = issue.id
        self.db.add(
            ImportItem(
                journal_id=self.journal_id,
                run_id=self.run_id,
                ojs_type="ISSUE",
                ojs_id=parsed.ojs_id,
                issue_id=issue_id,
            )
        )
        await self.db.commit()
        self.issues["import"] += 1
        return issue_id

    async def article(self, parsed: ParsedArticle, issue_id: uuid.UUID) -> None:
        mapped = map_article(parsed, self.primary)
        self.fills.apply(mapped, parsed.ojs_id)
        own_fills = self.fills.for_article(parsed.ojs_id)
        item = await self.item("ARTICLE", parsed.ojs_id)
        if item is not None:
            article = await self.db.get(Article, item.article_id)
            if (
                item.imported_updated_at is not None
                and article.updated_at > item.imported_updated_at
            ):
                self.articles["changed_locally"] += 1
                self.skipped.append(
                    {"ojs_id": parsed.ojs_id, "reason": CHANGED_LOCALLY}
                )
                return
            changed = await publishing.update_imported_article(
                self.db, article, await self.user(), mapped.fields
            )
            if not changed:
                if own_fills and item.fills != own_fills:
                    item.fills = own_fills
                    await self.db.commit()
                self.articles["unchanged"] += 1
                return
            item.imported_updated_at, item.run_id = article.updated_at, self.run_id
            item.fills = own_fills
            await self.db.commit()
            self.articles["update"] += 1
            return

        galley = next((g for g in parsed.galleys if g.size <= GALLEY_LIMIT), None)
        article = await publishing.import_article(
            self.db,
            await self.db.get(Issue, issue_id),
            await self.user(),
            mapped.fields,
            mapped.published_at,
            galley=(galley.path.read_bytes(), galley.file_name) if galley else None,
        )
        self.db.add(
            ImportItem(
                journal_id=self.journal_id,
                run_id=self.run_id,
                ojs_type="ARTICLE",
                ojs_id=parsed.ojs_id,
                article_id=article.id,
                ojs_url=ojs_url(self.base, parsed),
                imported_updated_at=article.updated_at,
                fills=own_fills,
            )
        )
        await self.db.commit()
        self.articles["import"] += 1

    def result(self) -> dict[str, Any]:
        return {
            "issues": dict(self.issues),
            "articles": dict(self.articles),
            "skipped": self.skipped,
        }


async def run_import(db: AsyncSession, run_id: uuid.UUID, path: Path) -> ImportRun:
    """IMPORTING → CHECKING → DONE (with `ojs_import.run.finished`), or FAILED
    at the first item that fails or if the check can't run. Commits after
    every item."""
    run = await db.get(ImportRun, run_id)
    if run is None or run.status != "IMPORTING":
        raise ValueError("Only a run in IMPORTING is imported")
    r = _Runner(db, run, await db.get(Journal, run.journal_id))
    r.fills = await Fills.load(db, run)
    at: tuple[str, str] | None = None
    try:
        with parse(path) as export:
            for parsed_issue in export.issues:
                at = ("ISSUE", parsed_issue.ojs_id)
                issue_id = await r.issue(parsed_issue)
                for parsed_article in parsed_issue.articles:
                    at = ("ARTICLE", parsed_article.ojs_id)
                    await r.article(parsed_article, issue_id)
        failure = None
    except Exception as exc:  # recorded on the run; the worker doesn't retry
        await db.rollback()
        failure = {
            "ojs_type": at[0] if at else None,
            "ojs_id": at[1] if at else None,
            "error": _message(exc),
        }
    run = await db.get(ImportRun, run_id)
    report = {**run.report, "result": r.result()}
    if failure is not None:
        run.status, run.report = "FAILED", {**report, "failure": failure}
        await db.commit()
        await db.refresh(run)
        return run

    run.status, run.report = "CHECKING", report
    await db.commit()
    try:
        await check_run(db, run_id, path)
    except Exception as exc:
        await db.rollback()
        run = await db.get(ImportRun, run_id)
        run.status = "FAILED"
        run.report = {
            **run.report,
            "failure": {"stage": "check", "error": _message(exc)},
        }
        await db.commit()
        await db.refresh(run)
        return run
    run = await db.get(ImportRun, run_id)
    run.status = "DONE"
    emit(
        db,
        RUN_FINISHED,
        actor=Actor.user(r.user_id),
        journal_id=r.journal_id,
        payload={"run_id": run_id},
    )
    await db.commit()
    await db.refresh(run)
    return run
