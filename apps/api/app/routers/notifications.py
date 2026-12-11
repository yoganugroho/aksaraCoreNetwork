"""
In-app notifications (SPEC-notifications R5).

Every query is scoped to the caller's user_id, and someone else's id answers
404 rather than 403, so ids can't be probed.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser, limiter, require_platform_role
from app.models.journal_membership import RoleEnum
from app.models.notification import Notification
from app.models.user import User
from app.notifications.types import NotificationType
from app.schemas.notification import (
    EmailStatusResponse,
    NotificationResponse,
    UnreadCount,
)
from app.services.notification_service import notify

router = APIRouter(prefix="/notifications", tags=["notifications"])
admin_router = APIRouter(prefix="/admin/notifications", tags=["admin"])

Db = Annotated[AsyncSession, Depends(get_db)]
SuperAdmin = Annotated[User, Depends(require_platform_role(RoleEnum.SUPER_ADMIN))]

_NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found")


async def _own(
    db: AsyncSession, user: User, notification_id: uuid.UUID
) -> Notification:
    row = (
        await db.execute(
            select(Notification).where(
                Notification.id == notification_id, Notification.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise _NOT_FOUND
    return row


@router.get("", response_model=list[NotificationResponse])
async def list_notifications(
    current_user: CurrentUser,
    db: Db,
    unread_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    # The id of the last notification on the previous page. Ordering is
    # (created_at, id), so rows created in one transaction aren't skipped.
    before: uuid.UUID | None = None,
) -> list[Notification]:
    """The caller's notifications, newest first."""
    query = select(Notification).where(Notification.user_id == current_user.id)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    if before is not None:
        cursor = await _own(db, current_user, before)
        query = query.where(
            tuple_(Notification.created_at, Notification.id)
            < tuple_(cursor.created_at, cursor.id)
        )
    query = query.order_by(Notification.created_at.desc(), Notification.id.desc())
    return list((await db.execute(query.limit(limit))).scalars())


@router.get("/unread-count", response_model=UnreadCount)
async def unread_count(current_user: CurrentUser, db: Db) -> UnreadCount:
    count = await db.scalar(
        select(func.count()).where(
            Notification.user_id == current_user.id, Notification.read_at.is_(None)
        )
    )
    return UnreadCount(count=count or 0)


@router.post("/read-all", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_read(current_user: CurrentUser, db: Db) -> None:
    await db.execute(
        update(Notification)
        .where(Notification.user_id == current_user.id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
    )
    await db.commit()


@router.post("/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_read(
    notification_id: uuid.UUID, current_user: CurrentUser, db: Db
) -> None:
    row = await _own(db, current_user, notification_id)
    if row.read_at is None:
        row.read_at = datetime.now(UTC)
        await db.commit()


@admin_router.post("/test-email", response_model=EmailStatusResponse)
@limiter.limit("5/minute")
async def send_test_email(
    request: Request, admin: SuperAdmin, db: Db
) -> EmailStatusResponse:
    """Send system.test_email to the caller. Poll GET /admin/notifications/{id}
    for the delivery result."""
    n = await notify(
        db,
        type=NotificationType.SYSTEM_TEST_EMAIL,
        recipient=admin,
        context={"name": admin.full_name},
    )
    await db.commit()  # queues the email
    return EmailStatusResponse(notification_id=n.id, email_status=n.email_status)


@admin_router.get("/{notification_id}", response_model=EmailStatusResponse)
async def email_status(
    notification_id: uuid.UUID, admin: SuperAdmin, db: Db
) -> EmailStatusResponse:
    """Delivery status of any notification (for the Settings test-email button)."""
    row = await db.get(Notification, notification_id)
    if row is None:
        raise _NOT_FOUND
    return EmailStatusResponse(
        notification_id=row.id,
        email_status=row.email_status,
        email_last_error=row.email_last_error,
    )
