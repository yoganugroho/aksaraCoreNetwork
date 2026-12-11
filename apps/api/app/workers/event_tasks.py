"""
Event handler delivery (SPEC-events R5), on the `events` queue.

One task per outbox row, queued after the emitting transaction commits. The
handler runs in a savepoint: if it raises, its writes are undone but the
attempt and error are kept. 5 attempts in all, then the row is FAILED.
Attempts are counted on the row, so a task re-queued by the sweep continues
the same count.

Celery beat runs two more tasks (E4): the sweep re-queues rows left PENDING
past their time (a crash or a broker outage between commit and queueing),
and the cleanup deletes delivered rows after 30 days. Events are never
deleted.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.events.handlers import get_handler
from app.models.domain_event import DomainEvent, EventOutbox, OutboxStatus
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

# Seconds before attempts 2, 3, 4 and 5; after the 5th failure the row is FAILED.
RETRY_COUNTDOWNS = (60, 300, 1800, 7200)
MAX_ATTEMPTS = len(RETRY_COUNTDOWNS) + 1
_ERROR_MAX = 500  # event_outbox.last_error length
# A PENDING row this far past its time was never queued, or its task was lost.
SWEEP_AFTER = timedelta(minutes=1)
SWEEP_BATCH = 500
KEEP_DELIVERED = timedelta(days=30)

_sessions: sessionmaker[Session] | None = None


def _session() -> Session:
    global _sessions
    if _sessions is None:
        _sessions = sessionmaker(create_engine(settings.database_url_sync))
    return _sessions()


def _now() -> datetime:
    return datetime.now(UTC)


@celery_app.task(
    bind=True,
    name="app.workers.event_tasks.deliver_event",
    max_retries=None,  # the row's attempt count decides
)
def deliver_event(self, outbox_id: str) -> None:
    """Run one handler for one event and record the outcome on the outbox row."""
    with _session() as db:
        # Row lock: a duplicate copy of this task waits, then sees DELIVERED.
        row = db.get(EventOutbox, uuid.UUID(outbox_id), with_for_update=True)
        if row is None or row.status != OutboxStatus.PENDING:
            return  # rolled back, already delivered, or given up on

        handler = get_handler(row.handler)
        if handler is None:
            row.status = OutboxStatus.FAILED
            row.last_error = f"Handler {row.handler!r} is not registered"
            db.commit()
            logger.error(
                "Outbox row %s: handler %s not registered", outbox_id, row.handler
            )
            return

        event = db.get(DomainEvent, row.event_id)
        row.attempts += 1
        try:
            with db.begin_nested():
                handler.fn(db, event)
        except Exception as exc:
            row.last_error = f"{type(exc).__name__}: {exc}"[:_ERROR_MAX]
            if row.attempts < MAX_ATTEMPTS:
                countdown = RETRY_COUNTDOWNS[row.attempts - 1]
                row.next_attempt_at = _now() + timedelta(seconds=countdown)
                db.commit()
                raise self.retry(countdown=countdown) from exc
            row.status = OutboxStatus.FAILED
            db.commit()
            logger.error(
                "Handler %s failed for event %s after %d attempts (%s)",
                row.handler,
                row.event_id,
                row.attempts,
                type(exc).__name__,
            )
            return

        row.status = OutboxStatus.DELIVERED
        row.delivered_at = _now()
        row.last_error = None
        db.commit()


@celery_app.task(name="app.workers.event_tasks.sweep_outbox")
def sweep_outbox() -> None:
    """Re-queue PENDING rows more than a minute past their time (criterion 5)."""
    now = _now()
    with _session() as db:
        rows = (
            db.execute(
                select(EventOutbox)
                .where(
                    EventOutbox.status == OutboxStatus.PENDING,
                    EventOutbox.next_attempt_at < now - SWEEP_AFTER,
                )
                .order_by(EventOutbox.next_attempt_at)
                .limit(SWEEP_BATCH)
                .with_for_update(skip_locked=True)
            )
            .scalars()
            .all()
        )
        ids = [str(row.id) for row in rows]
        # Not again for another minute, so a worker that is still down doesn't
        # collect a copy every sweep.
        for row in rows:
            row.next_attempt_at = now
        db.commit()
    # After the commit: deliver_event locks the same rows.
    for outbox_id in ids:
        deliver_event.apply_async(args=[outbox_id])
    if ids:
        logger.info("Sweep re-queued %d event outbox rows", len(ids))


@celery_app.task(name="app.workers.event_tasks.cleanup_outbox")
def cleanup_outbox() -> None:
    """Delete DELIVERED outbox rows older than 30 days. Events stay (R4)."""
    with _session() as db:
        result = db.execute(
            delete(EventOutbox).where(
                EventOutbox.status == OutboxStatus.DELIVERED,
                EventOutbox.delivered_at < _now() - KEEP_DELIVERED,
            )
        )
        db.commit()
    logger.info("Cleanup deleted %d delivered event outbox rows", result.rowcount)
