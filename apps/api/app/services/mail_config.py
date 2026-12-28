"""
Which mail server to use: the one a super admin saved under Settings, else
the SMTP_* and MAIL_* env values. A public demo never reads the saved one.
"""

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.secrets import decrypt_secret
from app.models.mail_settings import MailSettings
from app.services.mailer import SmtpConfig


async def saved(db: AsyncSession) -> MailSettings | None:
    if settings.feature_demo_mode:
        return None
    # A caller's half-built rows must not be flushed by this lookup
    with db.no_autoflush:
        return await db.get(MailSettings, 1)


def saved_sync(db: Session) -> MailSettings | None:
    return None if settings.feature_demo_mode else db.get(MailSettings, 1)


def smtp_config(row: MailSettings | None) -> SmtpConfig | None:
    """What to send with; None = email is off. ValueError if the stored
    password can't be read (ENCRYPTION_KEY changed)."""
    if row is None:
        return SmtpConfig.from_settings(settings) if settings.email_enabled else None
    return SmtpConfig(
        host=row.host,
        port=row.port,
        username=row.username,
        password=decrypt_secret(row.password_encrypted)
        if row.password_encrypted
        else "",
        security=row.security,
        mail_from=row.mail_from,
        mail_from_name=row.mail_from_name,
    )
