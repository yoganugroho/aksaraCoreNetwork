"""
Event log responses (SPEC-events R6). Each view has its own schema, an
allowlist: the author and reviewer items carry no ids and no payload.
"""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.models.domain_event import ActorType, OutboxStatus


class EventActor(BaseModel):
    type: ActorType
    id: uuid.UUID | None
    # Resolved at read time; None for SYSTEM and AGENT actors
    name: str | None


class EventResponse(BaseModel):
    """Staff and admin view: the whole event, actor by name."""

    id: uuid.UUID
    seq: int
    type: str
    occurred_at: datetime
    journal_id: uuid.UUID | None
    manuscript_id: uuid.UUID | None
    actor: EventActor
    payload: dict[str, Any]
    # Payload key -> name, for the type's user-id keys; missing if not found
    payload_names: dict[str, str]


class EventPage(BaseModel):
    items: list[EventResponse]
    # Pass as `before` for the next page; None on the last page
    next_cursor: int | None


class AuthorTimelineItem(BaseModel):
    type: str
    occurred_at: datetime
    # Staff and co-authors by name, reviewers by alias, anyone else None
    actor_name: str | None


class ReviewerTimelineItem(BaseModel):
    type: str
    occurred_at: datetime
    # Staff and the reviewer by name; authors as "Author" in double-blind
    actor_name: str | None


class OutboxRowResponse(BaseModel):
    id: uuid.UUID
    event_id: uuid.UUID
    event_type: str
    handler: str
    status: OutboxStatus
    attempts: int
    last_error: str | None
    next_attempt_at: datetime
    delivered_at: datetime | None
    created_at: datetime
