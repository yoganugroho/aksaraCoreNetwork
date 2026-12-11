"""
Reading the event log (SPEC-events R6).

Payloads hold ids only; names are looked up when a response is built, by the
view's rule. The author and reviewer views fail closed: an actor the caller
didn't list as staff, author or alias gets no name.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.events.registry import USER_ID, UnknownEventTypeError, get_event_type
from app.models.domain_event import ActorType, DomainEvent
from app.models.user import User
from app.schemas.event import (
    AuthorTimelineItem,
    EventActor,
    EventPage,
    EventResponse,
    ReviewerTimelineItem,
)

AUTHOR_ALIAS = "Author"


@dataclass(frozen=True)
class EventFilters:
    type_prefix: str | None = None
    manuscript_id: uuid.UUID | None = None
    actor_id: uuid.UUID | None = None
    occurred_from: datetime | None = None
    occurred_to: datetime | None = None


async def user_names(
    db: AsyncSession, ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, str]:
    ids = set(ids)
    if not ids:
        return {}
    rows = await db.execute(select(User.id, User.full_name).where(User.id.in_(ids)))
    return dict(rows.tuples().all())


def _user_ids(events: Iterable[DomainEvent]) -> set[uuid.UUID]:
    return {e.actor_id for e in events if e.actor_type == ActorType.USER}


def _payload_user_ids(event: DomainEvent) -> dict[str, uuid.UUID]:
    """The payload's user-id keys and their values. Unknown types have none."""
    try:
        kinds = get_event_type(event.type).payload
    except UnknownEventTypeError:
        return {}
    out = {}
    for key, kind in kinds.items():
        if kind is USER_ID and key in event.payload:
            try:
                out[key] = uuid.UUID(event.payload[key])
            except (TypeError, ValueError):
                pass
    return out


async def _staff_items(
    db: AsyncSession, events: list[DomainEvent]
) -> list[EventResponse]:
    payload_ids = {e.id: _payload_user_ids(e) for e in events}
    ids = _user_ids(events) | {u for p in payload_ids.values() for u in p.values()}
    names = await user_names(db, ids)
    return [_staff_item(e, names, payload_ids[e.id]) for e in events]


def _staff_item(
    event: DomainEvent,
    names: Mapping[uuid.UUID, str],
    payload_ids: Mapping[str, uuid.UUID],
) -> EventResponse:
    name = names.get(event.actor_id) if event.actor_type == ActorType.USER else None
    return EventResponse(
        id=event.id,
        seq=event.seq,
        type=event.type,
        occurred_at=event.occurred_at,
        journal_id=event.journal_id,
        manuscript_id=event.manuscript_id,
        actor=EventActor(type=event.actor_type, id=event.actor_id, name=name),
        payload=event.payload,
        payload_names={k: names[u] for k, u in payload_ids.items() if u in names},
    )


async def list_events(
    db: AsyncSession,
    *,
    journal_id: uuid.UUID | None,
    filters: EventFilters,
    before: int | None,
    limit: int,
) -> EventPage:
    """Events newest first; journal_id None means every journal and platform."""
    query = select(DomainEvent)
    if journal_id is not None:
        query = query.where(DomainEvent.journal_id == journal_id)
    if filters.type_prefix:
        query = query.where(
            DomainEvent.type.startswith(filters.type_prefix, autoescape=True)
        )
    if filters.manuscript_id:
        query = query.where(DomainEvent.manuscript_id == filters.manuscript_id)
    if filters.actor_id:
        query = query.where(DomainEvent.actor_id == filters.actor_id)
    if filters.occurred_from:
        query = query.where(DomainEvent.occurred_at >= filters.occurred_from)
    if filters.occurred_to:
        query = query.where(DomainEvent.occurred_at < filters.occurred_to)
    if before is not None:
        query = query.where(DomainEvent.seq < before)
    query = query.order_by(DomainEvent.seq.desc()).limit(limit + 1)

    events = list((await db.execute(query)).scalars())
    more = len(events) > limit
    events = events[:limit]
    return EventPage(
        items=await _staff_items(db, events),
        next_cursor=events[-1].seq if more else None,
    )


# ── Manuscript timeline ───────────────────────────────────────────────────


@dataclass(frozen=True)
class StaffView:
    """Every event of the manuscript, actors by name."""


@dataclass(frozen=True)
class AuthorView:
    """author_visible types only; reviewers by alias ("Reviewer 1")."""

    staff_ids: frozenset[uuid.UUID]
    author_ids: frozenset[uuid.UUID]
    reviewer_aliases: Mapping[uuid.UUID, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ReviewerView:
    """Only events of the reviewer's own assignments."""

    reviewer_id: uuid.UUID
    assignment_ids: frozenset[uuid.UUID]
    staff_ids: frozenset[uuid.UUID]
    author_ids: frozenset[uuid.UUID]
    double_blind: bool


TimelineView = StaffView | AuthorView | ReviewerView


def _visible(event: DomainEvent, view: TimelineView) -> bool:
    if isinstance(view, StaffView):
        return True
    try:
        etype = get_event_type(event.type)
    except UnknownEventTypeError:
        return False  # a type no longer in the code: staff only
    if isinstance(view, AuthorView):
        return etype.author_visible
    key = etype.assignment_key
    return key is not None and event.payload.get(key) in {
        str(a) for a in view.assignment_ids
    }


def _actor_name(
    event: DomainEvent, view: AuthorView | ReviewerView, names: Mapping[uuid.UUID, str]
) -> str | None:
    if event.actor_type != ActorType.USER:
        return None
    actor = event.actor_id
    if isinstance(view, AuthorView):
        if actor in view.reviewer_aliases:
            return view.reviewer_aliases[actor]
        named = view.staff_ids | view.author_ids
    else:
        if actor in view.author_ids:
            return AUTHOR_ALIAS if view.double_blind else names.get(actor)
        named = view.staff_ids | {view.reviewer_id}
    return names.get(actor) if actor in named else None


async def read_timeline(
    db: AsyncSession, manuscript_id: uuid.UUID, view: TimelineView
) -> list[EventResponse] | list[AuthorTimelineItem] | list[ReviewerTimelineItem]:
    """A manuscript's events, oldest first, filtered and named by the view.
    editorial-workflow picks the view (a staff member who is an author of the
    manuscript gets the author view)."""
    rows = await db.execute(
        select(DomainEvent)
        .where(DomainEvent.manuscript_id == manuscript_id)
        .order_by(DomainEvent.seq)
    )
    events = [e for e in rows.scalars() if _visible(e, view)]
    if isinstance(view, StaffView):
        return await _staff_items(db, events)
    names = await user_names(db, _user_ids(events))
    item = AuthorTimelineItem if isinstance(view, AuthorView) else ReviewerTimelineItem
    return [
        item(
            type=e.type,
            occurred_at=e.occurred_at,
            actor_name=_actor_name(e, view, names),
        )
        for e in events
    ]
