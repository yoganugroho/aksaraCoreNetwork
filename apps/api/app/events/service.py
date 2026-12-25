"""
emit() (SPEC-events R3): the only way to write a domain event.

emit() only calls session.add(), so it works with an AsyncSession (API) and a
sync Session (workers) alike. The event is part of the caller's transaction:
it exists exactly when the caller commits.

It also writes one outbox row per registered handler (R5). After the commit,
one delivery task per row goes to the `events` queue; a rollback queues
nothing.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import event as sa_event
from sqlalchemy.orm import Session

from app.events.handlers import handlers_for
from app.events.registry import EventPayloadError, build_payload, get_event_type
from app.models.domain_event import ActorType, DomainEvent, EventOutbox

logger = logging.getLogger(__name__)

# session.info key: outbox row ids to queue once this session commits
_PENDING = "events.pending_outbox"


class _Session(Protocol):
    info: dict

    def add(self, instance: object) -> None: ...


@dataclass(frozen=True)
class Actor:
    type: ActorType
    id: uuid.UUID | None = None

    @classmethod
    def user(cls, user_id: uuid.UUID) -> Actor:
        return cls(ActorType.USER, _require_uuid(user_id))

    @classmethod
    def agent(cls, token_id: uuid.UUID) -> Actor:
        return cls(ActorType.AGENT, _require_uuid(token_id))

    @classmethod
    def system(cls) -> Actor:
        return cls(ActorType.SYSTEM)


def _require_uuid(value: Any) -> uuid.UUID:
    if not isinstance(value, uuid.UUID):
        raise TypeError(f"expected a UUID, got {value!r}")
    return value


def emit(
    db: _Session,
    type: str,
    *,
    actor: Actor,
    journal_id: uuid.UUID | None = None,
    manuscript_id: uuid.UUID | None = None,
    payload: Mapping[str, Any] | None = None,
) -> DomainEvent:
    etype = get_event_type(type)
    for name, value in (("journal_id", journal_id), ("manuscript_id", manuscript_id)):
        if value is not None and not isinstance(value, uuid.UUID):
            raise EventPayloadError(f"{type}: {name} must be a UUID, got {value!r}")
    event = DomainEvent(
        id=uuid.uuid4(),
        type=etype.name,
        journal_id=journal_id,
        manuscript_id=manuscript_id,
        actor_type=actor.type,
        actor_id=actor.id,
        payload=build_payload(etype, payload or {}),
    )
    db.add(event)
    for handler in handlers_for(etype.name):
        row = EventOutbox(id=uuid.uuid4(), event_id=event.id, handler=handler.name)
        db.add(row)
        queue_after_commit(db, row.id)
    return event


def queue_after_commit(db: _Session, outbox_id: uuid.UUID) -> None:
    """Queue delivery of an outbox row once the caller's transaction commits."""
    db.info.setdefault(_PENDING, []).append(str(outbox_id))


@sa_event.listens_for(Session, "after_commit")
def _queue_after_commit(session: Session) -> None:
    if session.in_nested_transaction():
        return  # a savepoint; the real commit comes later
    from app.workers.event_tasks import deliver_event

    for outbox_id in session.info.pop(_PENDING, []):
        try:
            deliver_event.apply_async(args=[outbox_id])
        except Exception:
            # The rows are committed and stay PENDING; the sweep re-queues them.
            # Don't try the rest: each try blocks the API for half a second.
            logger.exception("Could not queue event outbox row %s", outbox_id)
            return


@sa_event.listens_for(Session, "after_rollback")
def _drop_after_rollback(session: Session) -> None:
    # An undone savepoint keeps the rest; the task skips a row that's gone
    if not session.in_nested_transaction():
        session.info.pop(_PENDING, None)
