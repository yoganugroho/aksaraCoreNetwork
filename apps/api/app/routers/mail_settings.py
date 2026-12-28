"""
SUPER_ADMIN: the mail server, saved in the database instead of the env.
The password is stored encrypted and never returned.
"""

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import require_platform_role
from app.core.errors import problem
from app.core.secrets import encrypt_secret
from app.demo.guards import demo_protected
from app.models.journal_membership import RoleEnum
from app.models.mail_settings import MailSettings
from app.models.user import User
from app.services import mail_config

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/mail-settings", tags=["admin"])

Db = Annotated[AsyncSession, Depends(get_db)]
SuperAdmin = Annotated[User, Depends(require_platform_role(RoleEnum.SUPER_ADMIN))]

Security = Literal["starttls", "ssl", "none"]
Trimmed = Annotated[str, StringConstraints(strip_whitespace=True)]


class MailSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: Trimmed = Field(max_length=255, pattern=r"^[A-Za-z0-9._-]+$")
    # Mail ports only, so the form can't be used to probe other services
    port: Literal[25, 465, 587, 2465, 2525, 2587]
    security: Security
    username: Trimmed = Field("", max_length=255, pattern=r"^[^\r\n]*$")
    # Blank = keep the stored one
    password: str = Field("", max_length=500)
    mail_from: EmailStr
    mail_from_name: Trimmed = Field(min_length=1, max_length=200, pattern=r"^[^\r\n]*$")


class MailSettingsRead(BaseModel):
    # Where the values in use come from
    source: Literal["SETTINGS", "ENV", "NONE"]
    # A public demo can't change them
    locked: bool
    host: str
    port: int
    security: Security
    username: str
    password_set: bool
    mail_from: str
    mail_from_name: str


async def _read(db: AsyncSession) -> MailSettingsRead:
    row = await mail_config.saved(db)
    values = row or settings
    prefix = "" if row else "smtp_"
    # Every demo visitor is an admin: the owner's values aren't theirs to see
    locked = settings.feature_demo_mode
    return MailSettingsRead(
        source="SETTINGS" if row else "ENV" if settings.email_enabled else "NONE",
        locked=locked,
        host="" if locked else getattr(values, f"{prefix}host"),
        port=getattr(values, f"{prefix}port"),
        security=getattr(values, f"{prefix}security"),
        username="" if locked else getattr(values, f"{prefix}username"),
        password_set=bool(row.password_encrypted if row else settings.smtp_password),
        mail_from="" if locked else values.mail_from,
        mail_from_name=values.mail_from_name,
    )


def _demo_locked() -> None:
    if settings.feature_demo_mode:
        raise demo_protected("Mail settings can't change in the demo.")


def _invalid(field: str, message: str):
    return problem(
        422, "invalid-mail-settings", "Invalid Mail Settings", message, {field: message}
    )


@router.get("", response_model=MailSettingsRead)
async def get_mail_settings(admin: SuperAdmin, db: Db) -> MailSettingsRead:
    return await _read(db)


@router.put("", response_model=MailSettingsRead)
async def put_mail_settings(
    body: MailSettingsIn, admin: SuperAdmin, db: Db
) -> MailSettingsRead:
    _demo_locked()
    if (
        body.security == "none"
        and not settings.debug
        and body.host not in settings.smtp_insecure_allowlist
    ):
        raise _invalid(
            "security",
            "Without encryption the password and the mail can be read on the way. "
            "Use starttls or ssl, or add the host to SMTP_INSECURE_ALLOWLIST.",
        )
    for field in ("username", "password"):
        # smtplib can't sign in with anything else
        if not getattr(body, field).isascii():
            raise _invalid(field, "Use only plain letters, digits and symbols (ASCII).")
    row = await db.get(MailSettings, 1)
    if not body.username:
        password = None
    elif body.password:
        password = encrypt_secret(body.password)
    elif (
        row
        and row.password_encrypted
        and (row.host, row.username) == (body.host, body.username)
    ):
        password = row.password_encrypted
    else:
        # Or changing the host would send the stored password to the new one
        raise _invalid(
            "password",
            "Type the password: a stored one is only used with the server and "
            "username it was saved for.",
        )
    if row is None:
        row = MailSettings(id=1)
        db.add(row)
    for name, value in body.model_dump(exclude={"password"}).items():
        setattr(row, name, value)
    row.password_encrypted = password
    await db.commit()
    logger.warning("Mail settings changed by user %s", admin.id)
    return await _read(db)


@router.delete("", response_model=MailSettingsRead)
async def delete_mail_settings(admin: SuperAdmin, db: Db) -> MailSettingsRead:
    """Back to the env values."""
    _demo_locked()
    row = await db.get(MailSettings, 1)
    if row is not None:
        await db.delete(row)
        await db.commit()
        logger.warning("Mail settings removed by user %s", admin.id)
    return await _read(db)
