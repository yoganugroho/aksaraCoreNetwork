"""
Email delivery task (SPEC-notifications R4), on the `notifications` queue.

Queued by notification_service with enqueue(), so logs show the notification
id only: `email` holds the unredacted message (it may contain a token link),
which must never be logged. Retries pass the same argsrepr again.
"""

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.models.notification import EmailStatus, Notification
from app.services import mail_config
from app.services.mailer import MailError, OutgoingEmail, send_email
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

# Seconds before retry 1, 2 and 3; after that the row is FAILED.
RETRY_COUNTDOWNS = (60, 300, 1500)
_ERROR_MAX = 500  # notifications.email_last_error length

_sessions: sessionmaker[Session] | None = None


def _session() -> Session:
    global _sessions
    if _sessions is None:
        _sessions = sessionmaker(create_engine(settings.database_url_sync))
    return _sessions()


@celery_app.task(
    bind=True,
    name="app.workers.notification_tasks.send_notification_email",
    max_retries=len(RETRY_COUNTDOWNS),
)
def send_notification_email(self, notification_id: str, email: dict[str, str]) -> None:
    """Send `email` ({to, subject, text, html}) and record the outcome on the row."""
    with _session() as db:
        # Row lock: a redelivered copy of this task waits, then sees SENT.
        row = db.get(Notification, uuid.UUID(notification_id), with_for_update=True)
        if row is None or row.email_status != EmailStatus.PENDING:
            return  # rolled back, already sent, or already given up on
        try:
            cfg = mail_config.smtp_config(mail_config.saved_sync(db))
        except ValueError:
            row.email_status = EmailStatus.FAILED
            row.email_last_error = (
                "The stored SMTP password can't be read. Save it again under Settings."
            )
            db.commit()
            logger.error(
                "Email for notification %s failed: SMTP password", notification_id
            )
            return
        if cfg is None:
            row.email_status = EmailStatus.SKIPPED
            db.commit()
            return

        row.email_attempts += 1
        try:
            send_email(OutgoingEmail(**email), cfg)
        except MailError as exc:
            # MailError text is already credential-free (mailer.py).
            row.email_last_error = str(exc)[:_ERROR_MAX]
            attempt = self.request.retries
            if not exc.permanent and attempt < len(RETRY_COUNTDOWNS):
                db.commit()
                raise self.retry(
                    countdown=RETRY_COUNTDOWNS[attempt],
                    argsrepr=repr((notification_id,)),
                    kwargsrepr="{}",
                )
            row.email_status = EmailStatus.FAILED
            db.commit()
            logger.error(
                "Email for notification %s failed (%s)",
                notification_id,
                type(exc).__name__,
            )
            return

        row.email_status = EmailStatus.SENT
        row.sent_at = datetime.now(UTC)
        row.email_last_error = None
        db.commit()
