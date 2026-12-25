"""
Sending the work saved by `enqueue()` (app/services/task_queue.py), on the
`events` queue. Celery beat runs the sweep, for rows whose own message was
lost: Redis was down, or the process stopped right after the commit.
"""

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.database import sync_session
from app.core.secrets import decrypt_secret
from app.models.queued_task import QueuedTask
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

# A row this old was never sent, or its message was lost.
SWEEP_AFTER = timedelta(minutes=1)
SWEEP_BATCH = 500


def _send(row_id: str) -> None:
    """Send the row's task and delete the row; a missing row was already sent,
    or rolled back."""
    with sync_session() as db:
        # Locked, so the sweep and the row's own message can't both send it
        row = db.get(QueuedTask, uuid.UUID(row_id), with_for_update=True)
        if row is None:
            return
        args = json.loads(decrypt_secret(row.args))
        celery_app.tasks[row.task].apply_async(
            args=args, argsrepr=repr(tuple(args[:1])), kwargsrepr="{}"
        )
        db.delete(row)
        db.commit()


@celery_app.task(name="app.workers.queue_tasks.send_queued")
def send_queued(row_id: str) -> None:
    _send(row_id)


@celery_app.task(name="app.workers.queue_tasks.sweep_queued")
def sweep_queued() -> None:
    with sync_session() as db:
        ids = db.scalars(
            select(QueuedTask.id)
            .where(QueuedTask.created_at < datetime.now(UTC) - SWEEP_AFTER)
            .order_by(QueuedTask.created_at)
            .limit(SWEEP_BATCH)
        ).all()
    for row_id in ids:
        try:
            _send(str(row_id))
        except Exception:
            logger.exception("Could not send queued task %s", row_id)
