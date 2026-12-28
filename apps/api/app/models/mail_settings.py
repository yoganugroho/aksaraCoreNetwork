"""
The mail server a super admin saved under Settings. No row = the SMTP_* and
MAIL_* env values are used (services/mail_config.py).
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class MailSettings(Base):
    """One row."""

    __tablename__ = "mail_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_mail_settings_one_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    security: Mapped[str] = mapped_column(String(8), nullable=False)
    username: Mapped[str] = mapped_column(String(255), nullable=False)
    # Encrypted with ENCRYPTION_KEY (app/core/secrets.py), never returned
    password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    mail_from: Mapped[str] = mapped_column(String(320), nullable=False)
    mail_from_name: Mapped[str] = mapped_column(String(200), nullable=False)
