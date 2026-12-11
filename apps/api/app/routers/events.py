"""
Event log read API and outbox admin (SPEC-events R5, R6).

The manuscript timeline is not here: editorial-workflow exposes it and calls
app.events.read.read_timeline with the caller's view.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import (
    JournalAccess,
    require_journal_role,
    require_platform_role,
)
from app.events.read import EventFilters, list_events
from app.events.service import queue_after_commit
from app.models.domain_event import DomainEvent, EventOutbox, OutboxStatus
from app.models.journal_membership import RoleEnum
from app.models.user import User
from app.schemas.event import EventPage, OutboxRowResponse

router = APIRouter(prefix="/journals/{journal_id}/events", tags=["events"])
admin_router = APIRouter(prefix="/admin/events", tags=["admin"])

Db = Annotated[AsyncSession, Depends(get_db)]
SuperAdmin = Annotated[User, Depends(require_platform_role(RoleEnum.SUPER_ADMIN))]
LogReader = Annotated[
    JournalAccess,
    Depends(require_journal_role(RoleEnum.JOURNAL_MANAGER, RoleEnum.EDITOR_IN_CHIEF)),
]
Limit = Annotated[int, Query(ge=1, le=100)]


def _filters(
    type: Annotated[str | None, Query(description="Type prefix")] = None,
    manuscript_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    occurred_from: Annotated[datetime | None, Query(alias="from")] = None,
    occurred_to: Annotated[datetime | None, Query(alias="to")] = None,
) -> EventFilters:
    return EventFilters(type, manuscript_id, actor_id, occurred_from, occurred_to)


Filters = Annotated[EventFilters, Depends(_filters)]


@router.get("", response_model=EventPage)
async def journal_events(
    access: LogReader,
    db: Db,
    filters: Filters,
    before: Annotated[
        int | None, Query(description="next_cursor of the previous page")
    ] = None,
    limit: Limit = 50,
) -> EventPage:
    """The journal's event log, newest first."""
    return await list_events(
        db, journal_id=access.journal.id, filters=filters, before=before, limit=limit
    )


@admin_router.get("", response_model=EventPage)
async def all_events(
    admin: SuperAdmin,
    db: Db,
    filters: Filters,
    journal_id: uuid.UUID | None = None,
    before: int | None = None,
    limit: Limit = 50,
) -> EventPage:
    """Every journal's events and platform events, newest first."""
    return await list_events(
        db, journal_id=journal_id, filters=filters, before=before, limit=limit
    )


def _outbox_response(row: EventOutbox, event_type: str) -> OutboxRowResponse:
    return OutboxRowResponse(
        id=row.id,
        event_id=row.event_id,
        event_type=event_type,
        handler=row.handler,
        status=row.status,
        attempts=row.attempts,
        last_error=row.last_error,
        next_attempt_at=row.next_attempt_at,
        delivered_at=row.delivered_at,
        created_at=row.created_at,
    )


@admin_router.get("/outbox", response_model=list[OutboxRowResponse])
async def outbox_rows(
    admin: SuperAdmin,
    db: Db,
    status_: Annotated[OutboxStatus, Query(alias="status")] = OutboxStatus.FAILED,
    limit: Limit = 50,
) -> list[OutboxRowResponse]:
    """Outbox rows in one status, newest first (default: FAILED)."""
    rows = await db.execute(
        select(EventOutbox, DomainEvent.type)
        .join(DomainEvent, DomainEvent.id == EventOutbox.event_id)
        .where(EventOutbox.status == status_)
        .order_by(EventOutbox.created_at.desc(), EventOutbox.id)
        .limit(limit)
    )
    return [_outbox_response(row, event_type) for row, event_type in rows.tuples()]


@admin_router.post("/outbox/{outbox_id}/retry", response_model=OutboxRowResponse)
async def retry_outbox_row(
    outbox_id: uuid.UUID, admin: SuperAdmin, db: Db
) -> OutboxRowResponse:
    """Give a FAILED row a fresh set of attempts and queue it."""
    result = await db.execute(
        select(EventOutbox, DomainEvent.type)
        .join(DomainEvent, DomainEvent.id == EventOutbox.event_id)
        .where(EventOutbox.id == outbox_id)
        .with_for_update(of=EventOutbox)
    )
    found = result.tuples().one_or_none()
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Outbox row not found")
    row, event_type = found
    if row.status != OutboxStatus.FAILED:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Only a FAILED row can be retried"
        )
    row.status = OutboxStatus.PENDING
    row.attempts = 0
    row.next_attempt_at = datetime.now(UTC)
    queue_after_commit(db, row.id)
    await db.commit()
    return _outbox_response(row, event_type)
