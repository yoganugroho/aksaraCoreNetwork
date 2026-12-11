"""
notify(): the one way to send a notification (SPEC-notifications R3).

It renders the templates, adds a notifications row to the caller's session
and, if the row is emailed, queues the send for after the caller's commit.
A rollback queues nothing. The caller owns the transaction.
"""

import logging
import uuid
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from pydantic import EmailStr, TypeAdapter
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.notification import EmailStatus, Notification
from app.models.user import User
from app.notifications.types import REGISTRY, NotificationType, render
from app.repositories.user_repository import UserRepository

logger = logging.getLogger(__name__)

# session.info key: emails to queue once this session commits
_PENDING = "notifications.pending_emails"
_EMAIL = TypeAdapter(EmailStr)


def _check_link_path(link_path: str | None) -> None:
    if link_path is None:
        return
    parts = urlsplit(link_path)
    if (
        not link_path.startswith("/")
        or link_path.startswith("//")
        or "\\" in link_path  # browsers read "/\host" as "//host"
        or parts.scheme
        or parts.netloc
    ):
        raise ValueError("link_path must be a relative app path such as /dashboard")


async def notify(
    db: AsyncSession,
    *,
    type: NotificationType,
    recipient: User | str,
    context: Mapping[str, Any],
    journal_id: uuid.UUID | None = None,
    link_path: str | None = None,
) -> Notification:
    """Render, add the row to the caller's session, and queue the email to
    send after the caller's transaction commits."""
    _check_link_path(link_path)
    spec = REGISTRY[type]

    if isinstance(recipient, User):
        user: User | None = recipient
        email = recipient.email
    else:
        email = _EMAIL.validate_python(recipient)  # ValidationError is a ValueError
        user = await UserRepository(db).get_by_email(email)
        if user is not None:
            email = user.email

    sent = render(type, context)
    stored = render(type, context, redact_links=True) if spec.link_keys else sent
    emailed = spec.sends_email and settings.email_enabled

    notification = Notification(
        id=uuid.uuid4(),
        user_id=user.id if user else None,
        recipient_email=email,
        type=type.value,
        journal_id=journal_id,
        subject=stored.subject,
        body_text=stored.text,
        link_path=link_path,
        email_status=EmailStatus.PENDING if emailed else EmailStatus.SKIPPED,
    )
    db.add(notification)
    if emailed:
        db.info.setdefault(_PENDING, []).append(
            (
                str(notification.id),
                {
                    "to": email,
                    "subject": sent.subject,
                    "text": sent.text,
                    "html": sent.html,
                },
            )
        )
    return notification


@event.listens_for(Session, "after_commit")
def _queue_after_commit(session: Session) -> None:
    from app.workers.notification_tasks import send_notification_email

    for notification_id, email in session.info.pop(_PENDING, []):
        try:
            send_notification_email.apply_async(
                args=[notification_id, email],
                # Logs and events show the id only, never the body or a token.
                argsrepr=repr((notification_id,)),
                kwargsrepr="{}",
            )
        except Exception:
            # The row is committed; failing the caller now would only confuse
            # it. The row stays PENDING and the id is logged.
            logger.exception(
                "Could not queue email for notification %s", notification_id
            )


@event.listens_for(Session, "after_rollback")
def _drop_after_rollback(session: Session) -> None:
    session.info.pop(_PENDING, None)
