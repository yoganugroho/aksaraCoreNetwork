"""
ARN's messages to this install (SPEC-pool-connector R6): signed webhooks,
and polling for installs ARN can't reach. Both go through `handle`.

Signing (pool-api.yaml): `ARN-Signature: v1=<hex>` is HMAC-SHA256 over
`{ARN-Timestamp}.{raw body}`, keyed with the journal's webhook secret. A
signature that doesn't match, or a timestamp more than 300 seconds from this
clock, is refused and changes nothing.

`handle` notes ARN's event id first, so an event delivered twice, or once by
webhook and once by polling, is handled once (criteria 5 and 6). An event for
a job that isn't this journal's is noted and ignored. Then the job follows
ARN's state; later tasks add what each event sets off (the invitation on
`job.funded`, PC6).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.events import Actor, emit
from app.models.pool import (
    ConnectionStatus,
    JournalPoolConnection,
    PoolEventSeen,
    PoolJob,
    PoolJobStatus,
)
from app.pool_connector.client import ArnClient, ArnError
from app.pool_connector.events import APPLICATION_RECEIVED, MESSAGE_HANDLED
from app.pool_connector.funding import on_accepted, on_funded

logger = logging.getLogger(__name__)

TOLERANCE_SECONDS = 300

# The event types in ARN's contract
TYPES = (
    "application.received",
    "job.funded",
    "job.accepted",
    "job.expired",
    "job.cancelled",
    "payout.sent",
    "dispute.opened",
)


def now() -> datetime:
    """The clock signatures are checked against; tests freeze it."""
    return datetime.now(UTC)


def signature(secret: str, timestamp: str, body: bytes) -> str:
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256)
    return f"v1={mac.hexdigest()}"


def verify(
    secret: str,
    timestamp: str | None,
    body: bytes,
    given: str | None,
    *,
    now: datetime,
) -> bool:
    if not secret or not timestamp or not given or not timestamp.isdigit():
        return False
    if abs(now.timestamp() - int(timestamp)) > TOLERANCE_SECONDS:
        return False
    return hmac.compare_digest(signature(secret, timestamp, body), given)


Handler = Callable[[AsyncSession, PoolJob, dict[str, Any]], Awaitable[None]]


async def _nothing(db: AsyncSession, job: PoolJob, event: dict) -> None:
    return None


async def _application(db: AsyncSession, job: PoolJob, event: dict) -> None:
    """The list itself is ARN's, read live; this tells the round there's
    someone new (ids and values only, no name)."""
    via = (event.get("data") or {}).get("via")
    emit(
        db,
        APPLICATION_RECEIVED,
        actor=Actor.system(),
        journal_id=job.journal_id,
        payload={
            "pool_job_id": job.id,
            "via": via if via in ("application", "invitation") else "application",
        },
    )


def _set(state: PoolJobStatus) -> Handler:
    async def set_state(db: AsyncSession, job: PoolJob, event: dict) -> None:
        job.status = state.value

    return set_state


async def _cancelled(db: AsyncSession, job: PoolJob, event: dict) -> None:
    """Closed; or, `reposted` (a reviewer declined a free job), open again
    with the other applicants, so the editor can confirm another."""
    if not (event.get("data") or {}).get("reposted"):
        job.status = PoolJobStatus.CANCELLED.value
        return
    job.status = PoolJobStatus.OPEN.value
    job.confirmed_reviewer_id = None
    job.confirmed_orcid = None
    job.confirmed_name = None
    job.confirmed_by = None
    job.pay_url = None
    job.funding_deadline = None
    job.acceptance_deadline = None


# What each event does to the job. PC8 adds rounds and payouts.
HANDLERS: dict[str, Handler] = {
    "application.received": _application,
    "job.funded": on_funded,
    "job.accepted": on_accepted,
    "job.expired": _set(PoolJobStatus.EXPIRED),
    "job.cancelled": _cancelled,
    "payout.sent": _nothing,
    "dispute.opened": _nothing,
}


async def handle(
    db: AsyncSession,
    journal_id: uuid.UUID,
    event: dict[str, Any],
    *,
    now: datetime | None = None,
) -> bool:
    """Handle one ARN event for the journal. True if it was new; False if it
    was already handled. Commits."""
    now = now or datetime.now(UTC)
    event_id = str(event.get("id", ""))
    event_type = str(event.get("type", ""))
    if not event_id or event_type not in TYPES:
        logger.warning("pool: ignored an event with no id or an unknown type")
        return False
    try:
        async with db.begin_nested():
            db.add(
                PoolEventSeen(
                    event_id=event_id[:40],
                    journal_id=journal_id,
                    type=event_type,
                    handled_at=now,
                )
            )
    except IntegrityError:
        return False

    job = None
    try:
        job_id = uuid.UUID(str(event.get("job_id")))
    except ValueError:
        job_id = None
    if job_id is not None:
        job = await db.get(PoolJob, job_id, with_for_update=True)
    if job is None or job.journal_id != journal_id:
        logger.warning("pool: event %s is for no job of this journal", event_id)
        await db.commit()
        return True

    await HANDLERS[event_type](db, job, event)
    emit(
        db,
        MESSAGE_HANDLED,
        actor=Actor.system(),
        journal_id=journal_id,
        payload={"pool_job_id": job.id, "type": event_type},
    )
    await db.commit()
    return True


async def poll_journal(db: AsyncSession, journal_id: uuid.UUID) -> int:
    """Read the journal's queue on ARN from its cursor, with its own key, and
    handle each event; returns how many were new. Webhooks never move the
    cursor; an event both delivered and polled is handled once."""
    handled = 0
    while True:
        arn = await ArnClient.for_journal(db, journal_id)
        connection: JournalPoolConnection = arn.connection
        params = {"limit": 100}
        if connection.poll_cursor:
            params["after"] = connection.poll_cursor
        page = await arn.request("GET", "/connections/me/events", params=params)
        events = page.get("events", [])
        for event in events:
            if await handle(db, journal_id, event):
                handled += 1
            connection = await db.get(JournalPoolConnection, journal_id)
            connection.poll_cursor = str(event["id"])[:40]
            await db.commit()
        if not events or not page.get("has_more"):
            await db.commit()
            return handled


async def poll_all(db: AsyncSession) -> dict[str, int]:
    """Every connected journal, each on its own key. One journal's failure
    doesn't stop the others."""
    if not settings.feature_reviewer_pool:
        return {"journals": 0, "events": 0, "failed": 0}
    ids = list(
        await db.scalars(
            select(JournalPoolConnection.journal_id).where(
                JournalPoolConnection.status == ConnectionStatus.CONNECTED.value
            )
        )
    )
    events = failed = 0
    for journal_id in ids:
        try:
            events += await poll_journal(db, journal_id)
        except ArnError as exc:
            await db.rollback()
            failed += 1
            logger.warning("pool: polling journal %s failed: %s", journal_id, exc.code)
    return {"journals": len(ids), "events": events, "failed": failed}
