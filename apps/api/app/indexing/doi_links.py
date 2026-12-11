"""
"Update DOI links" for a finished OJS import (tasks/indexing X16;
SPEC-ojs-import R6, domain-model decision 10).

Imported articles keep their DOIs, which still lead to the old OJS pages,
and are never deposited automatically. This is the one way they are: one
Crossref deposit per imported DOI of the run's export, a `deposit_attempts`
row like any other, sent by the usual task. The deposit keeps the DOI and
gives Crossref the article's new landing page.

- a DOI with another prefix than the journal's is listed and not sent (it
  belongs to another Crossref member, or was mistyped in OJS);
- an article whose latest Crossref attempt is registered, or still on its
  way, is skipped, so a second click sends nothing twice.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.indexing.deposit_events import CROSSREF, latest_attempt, queue_after_commit
from app.models.deposit_attempt import DepositAttempt
from app.models.journal_indexing_settings import JournalIndexingSettings
from app.models.ojs_import import ImportItem, ImportRun
from app.models.publishing import Article
from app.submissions.service import problem

IN_FLIGHT = ("PENDING", "SUBMITTED")


def _refused(message: str):
    return problem(409, "cannot-update-doi-links", "Cannot Update DOI Links", message)


async def update_doi_links(
    db: AsyncSession, journal_id: uuid.UUID, run_id: uuid.UUID
) -> dict[str, Any]:
    """Queues the deposits and commits. Returns what was queued, skipped
    (with why) and left out for its prefix. The caller checked the manager."""
    run = await db.get(ImportRun, run_id)
    if run is None or run.journal_id != journal_id:
        raise problem(404, "not-found", "Not Found", "No such import run")
    if run.status != "DONE":
        raise _refused("DOI links are updated for a finished import run")
    if not settings.feature_doi_registration:
        raise _refused("DOI registration is turned off on this instance")
    indexing = await db.get(JournalIndexingSettings, journal_id)
    if indexing is None or not indexing.doi_prefix:
        raise _refused("Set the journal's DOI prefix in its indexing settings first")
    prefix = indexing.doi_prefix.lower()

    wanted = [d["ojs_id"] for d in (run.report.get("dois") or {}).get("articles", [])]
    items = {
        i.ojs_id: i
        for i in (
            await db.execute(
                select(ImportItem).where(
                    ImportItem.journal_id == journal_id,
                    ImportItem.ojs_type == "ARTICLE",
                    ImportItem.ojs_id.in_(wanted),
                )
            )
        ).scalars()
    }
    queued, skipped, other_prefix = [], [], []
    for ojs_id in wanted:
        item = items.get(ojs_id)
        article = await db.get(Article, item.article_id) if item else None
        if article is None or not article.doi or article.status != "PUBLISHED":
            continue
        entry = {"ojs_id": ojs_id, "doi": article.doi}
        if article.doi.split("/", 1)[0].lower() != prefix:
            other_prefix.append(entry)
            continue
        latest = await db.scalar(latest_attempt(article.id, CROSSREF))
        if latest is not None and latest.status == "REGISTERED":
            skipped.append({**entry, "reason": "already updated"})
            continue
        if latest is not None and latest.status in IN_FLIGHT:
            skipped.append({**entry, "reason": "in progress"})
            continue
        attempt = DepositAttempt(article_id=article.id, target=CROSSREF)
        db.add(attempt)
        await db.flush()
        queue_after_commit(db.sync_session, attempt.id)
        queued.append({**entry, "attempt_id": str(attempt.id)})
    await db.commit()
    return {"queued": queued, "skipped": skipped, "other_prefix": other_prefix}
