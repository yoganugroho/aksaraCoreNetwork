"""Finishing a deposit attempt, for every target (tasks/indexing X11, X12)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.events import Actor, emit
from app.indexing.deposit_events import DEPOSIT_FAILED, DEPOSIT_SUCCEEDED
from app.models.deposit_attempt import DepositAttempt
from app.models.publishing import Article


def now() -> datetime:
    return datetime.now(UTC)


async def finish(
    db: AsyncSession,
    attempt: DepositAttempt,
    status: str,
    messages: list[str],
    log: str | None = None,
) -> None:
    """REGISTERED or FAILED, with the event saying so. Commits."""
    attempt.status = status
    attempt.messages = messages
    if log is not None:
        attempt.response_log = log
    attempt.finished_at = now()
    article = await db.get(Article, attempt.article_id)
    emit(
        db,
        DEPOSIT_SUCCEEDED if status == "REGISTERED" else DEPOSIT_FAILED,
        actor=Actor.system(),
        journal_id=article.journal_id,
        payload={
            "article_id": article.id,
            "attempt_id": attempt.id,
            "target": attempt.target,
        },
    )
    await db.commit()
