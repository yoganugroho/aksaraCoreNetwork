"""
enqueue(): give work to a Celery task from inside a transaction.

It only adds a row, so it works with an AsyncSession (API) and a sync Session
(workers) alike, and the work exists exactly when the caller commits. After
the commit a small task on the `events` queue sends it
(app/workers/queue_tasks.py); if Redis is down then, the sweep sends it within
a minute or two of Redis coming back.

A task can be sent twice (a crash between sending it and deleting the row), so
it must leave finished work alone.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Protocol

from celery import Task
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.secrets import encrypt_secret
from app.models.queued_task import QueuedTask

logger = logging.getLogger(__name__)

# session.info key: queued_tasks ids to send once this session commits
_PENDING = "task_queue.pending"


class _Session(Protocol):
    info: dict

    def add(self, instance: object) -> None: ...


def enqueue(db: _Session, task: Task, *args: Any) -> None:
    """Run `task(*args)` in the worker once `db` commits. The args must be
    JSON; logs show only the first one, so make it an id."""
    row = QueuedTask(
        id=uuid.uuid4(), task=task.name, args=encrypt_secret(json.dumps(args))
    )
    db.add(row)
    db.info.setdefault(_PENDING, []).append(str(row.id))


@event.listens_for(Session, "after_commit")
def _send_after_commit(session: Session) -> None:
    if session.in_nested_transaction():
        return  # a savepoint; the real commit comes later
    from app.workers.queue_tasks import send_queued

    for row_id in session.info.pop(_PENDING, []):
        try:
            send_queued.apply_async(args=[row_id])
        except Exception:
            # The rows are committed; the sweep sends them. Don't try the rest:
            # each try blocks the API for about half a second.
            logger.exception("Could not send queued task %s", row_id)
            return


@event.listens_for(Session, "after_rollback")
def _drop_after_rollback(session: Session) -> None:
    # After an undone savepoint the rest still counts; its own rows are gone,
    # and sending a missing row does nothing.
    if not session.in_nested_transaction():
        session.info.pop(_PENDING, None)
