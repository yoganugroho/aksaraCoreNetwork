"""
notify(): the one way to send a notification (SPEC-notifications R3).

It renders the templates, adds a notifications row to the caller's session
and, if the row is emailed, queues the send with enqueue(): it goes out after
the caller's commit, and a rollback sends nothing. The caller owns the
transaction.
"""

import uuid
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from pydantic import EmailStr, TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.notification import EmailStatus, Notification
from app.models.user import User
from app.notifications.types import REGISTRY, NotificationType, render
from app.repositories.user_repository import UserRepository
from app.services import mail_config
from app.services.task_queue import enqueue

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

    saved = await mail_config.saved(db)
    if saved is not None:
        context = {"site_name": saved.mail_from_name, **context}
    sent = render(type, context)
    stored = render(type, context, redact_links=True) if spec.link_keys else sent
    emailed = spec.sends_email and (saved is not None or settings.email_enabled)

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
        from app.workers.notification_tasks import send_notification_email

        enqueue(
            db,
            send_notification_email,
            str(notification.id),
            {
                "to": email,
                "subject": sent.subject,
                "text": sent.text,
                "html": sent.html,
            },
        )
    return notification
