"""
indexing background work (task X11), on its own `indexing` queue so a slow
Crossref never delays email or AI jobs.

- crossref_deposit: send one attempt. Network errors retry with backoff;
  after the last retry the attempt is FAILED. Crossref's own refusals are
  not retried (deposits.send records them).
- crossref_poll: fetch the submission log until Crossref has processed the
  file. After the last poll the attempt stays SUBMITTED for the daily check.
- doaj_push: push one attempt to DOAJ (X12); it answers at once. Network
  errors, 429 and 5xx retry like crossref_deposit (DOAJ allows two requests
  a second).
- recheck_submitted (beat, daily): one more poll for every attempt
  SUBMITTED over a day ago, and a send for every attempt still PENDING a
  day after it was made (its task never reached the worker; a day is well
  past the send retries, so it can't be one still retrying).
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.workers.celery_app import celery_app

# Seconds before send retries 1-4
SEND_RETRIES = (60, 300, 1800, 7200)
# Seconds before each poll; Crossref usually processes a file within minutes
POLLS = (120, 600, 1800, 3600, 3600, 3600)
STUCK_AFTER = timedelta(days=1)


def _run(fn: Callable[..., Awaitable[Any]], *args: Any) -> Any:
    async def main() -> Any:
        engine = create_async_engine(settings.database_url)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                return await fn(db, *args)
        finally:
            await engine.dispose()

    return asyncio.run(main())


@celery_app.task(
    bind=True,
    name="app.workers.indexing_tasks.crossref_deposit",
    max_retries=len(SEND_RETRIES),
)
def crossref_deposit(self, attempt_id: str) -> None:
    from app.indexing.crossref import deposits

    try:
        outcome = _run(deposits.send, uuid.UUID(attempt_id))
    except httpx.HTTPError as exc:
        if self.request.retries < len(SEND_RETRIES):
            raise self.retry(countdown=SEND_RETRIES[self.request.retries], exc=exc)
        _run(
            deposits.fail,
            uuid.UUID(attempt_id),
            f"Crossref couldn't be reached ({type(exc).__name__}). Try again later.",
        )
        return
    if outcome == "poll":
        crossref_poll.apply_async(args=[attempt_id, 0], countdown=POLLS[0])


@celery_app.task(name="app.workers.indexing_tasks.crossref_poll")
def crossref_poll(attempt_id: str, n: int) -> None:
    from app.indexing.crossref import deposits

    try:
        outcome = _run(deposits.check, uuid.UUID(attempt_id))
    except httpx.HTTPError:
        outcome = "poll"
    if outcome == "poll" and n + 1 < len(POLLS):
        crossref_poll.apply_async(args=[attempt_id, n + 1], countdown=POLLS[n + 1])


@celery_app.task(
    bind=True,
    name="app.workers.indexing_tasks.doaj_push",
    max_retries=len(SEND_RETRIES),
)
def doaj_push(self, attempt_id: str) -> None:
    from app.indexing.doaj import push

    try:
        _run(push.send, uuid.UUID(attempt_id))
    except httpx.HTTPError as exc:
        if self.request.retries < len(SEND_RETRIES):
            raise self.retry(countdown=SEND_RETRIES[self.request.retries], exc=exc)
        _run(
            push.fail,
            uuid.UUID(attempt_id),
            f"DOAJ couldn't be reached ({type(exc).__name__}). Try again later.",
        )


async def _stuck(db: AsyncSession) -> list[str]:
    from app.models.deposit_attempt import DepositAttempt

    rows = await db.scalars(
        select(DepositAttempt.id).where(
            DepositAttempt.status == "SUBMITTED",
            DepositAttempt.submitted_at < datetime.now(UTC) - STUCK_AFTER,
        )
    )
    return [str(i) for i in rows]


async def _unsent(db: AsyncSession) -> list[tuple[str, str]]:
    from app.models.deposit_attempt import DepositAttempt

    rows = await db.execute(
        select(DepositAttempt.id, DepositAttempt.target).where(
            DepositAttempt.status == "PENDING",
            DepositAttempt.created_at < datetime.now(UTC) - STUCK_AFTER,
        )
    )
    return [(str(i), target) for i, target in rows]


@celery_app.task(name="app.workers.indexing_tasks.recheck_submitted")
def recheck_submitted() -> int:
    stuck = _run(_stuck)
    for attempt_id in stuck:
        crossref_poll.delay(attempt_id, len(POLLS) - 1)  # one check, no follow-ups
    unsent = _run(_unsent)
    for attempt_id, target in unsent:
        (crossref_deposit if target == "CROSSREF" else doaj_push).delay(attempt_id)
    return len(stuck) + len(unsent)
