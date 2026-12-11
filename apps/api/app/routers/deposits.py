"""
An article's Crossref and DOAJ deposits, for the staff who run its issue
(tasks/indexing X14): the attempts behind the status badges, and the retry
button.

    GET  /articles/{article_id}/deposits            newest first
    POST /articles/{article_id}/deposits/{target}   crossref | doaj: a new attempt
    POST /journals/{journal_id}/imports/{run_id}/update-doi-links   (X16, manager)

Access is publishing's (journal manager, editor-in-chief, super admin). A
retry is refused while the target's latest attempt is still in flight, and
for an article that isn't published.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser, JournalAccess, require_journal_role
from app.indexing import doi_links
from app.indexing.deposit_events import latest_attempt, queue_after_commit
from app.models.deposit_attempt import DepositAttempt
from app.models.journal_membership import RoleEnum
from app.publishing import service as publishing
from app.submissions.service import problem

router = APIRouter(tags=["indexing"])

HISTORY = 50


class DepositAttemptView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    target: str
    status: str
    doi: str | None
    messages: list[str]
    response_log: str | None
    created_at: datetime
    submitted_at: datetime | None
    finished_at: datetime | None


@router.get("/articles/{article_id}/deposits", response_model=list[DepositAttemptView])
async def list_deposits(
    article_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> list[DepositAttempt]:
    await publishing.get_article(db, article_id, user)
    rows = await db.scalars(
        select(DepositAttempt)
        .where(DepositAttempt.article_id == article_id)
        .order_by(DepositAttempt.created_at.desc(), DepositAttempt.id.desc())
        .limit(HISTORY)
    )
    return list(rows)


@router.post(
    "/articles/{article_id}/deposits/{target}",
    response_model=DepositAttemptView,
    status_code=status.HTTP_201_CREATED,
)
async def retry_deposit(
    article_id: uuid.UUID,
    target: Literal["crossref", "doaj"],
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> DepositAttempt:
    article = await publishing.get_article(db, article_id, user)
    if article.status != "PUBLISHED":
        raise problem(
            409,
            "not-published",
            "Not published",
            "Only a published article can be deposited.",
        )
    target_name = target.upper()
    latest = await db.scalar(latest_attempt(article_id, target_name))
    if latest is not None and latest.status in ("PENDING", "SUBMITTED"):
        raise problem(
            409,
            "deposit-in-flight",
            "Deposit in progress",
            "The last deposit hasn't finished yet.",
        )
    attempt = DepositAttempt(article_id=article_id, target=target_name)
    db.add(attempt)
    await db.flush()
    queue_after_commit(db.sync_session, attempt.id, target_name)
    await db.commit()
    await db.refresh(attempt)
    return attempt


# ── "Update DOI links" for an OJS import (X16) ────────────────────────────

Manager = Annotated[
    JournalAccess, Depends(require_journal_role(RoleEnum.JOURNAL_MANAGER))
]


class DoiLinkEntry(BaseModel):
    ojs_id: str
    doi: str
    attempt_id: uuid.UUID | None = None
    reason: str | None = None


class DoiLinksResult(BaseModel):
    queued: list[DoiLinkEntry]
    skipped: list[DoiLinkEntry]
    other_prefix: list[DoiLinkEntry]


@router.post(
    "/journals/{journal_id}/imports/{run_id}/update-doi-links",
    response_model=DoiLinksResult,
    response_model_exclude_none=True,
)
async def update_doi_links(
    run_id: uuid.UUID, access: Manager, db: AsyncSession = Depends(get_db)
) -> dict:
    """One Crossref deposit per DOI of a finished import, with the new page."""
    return await doi_links.update_doi_links(db, access.journal.id, run_id)
