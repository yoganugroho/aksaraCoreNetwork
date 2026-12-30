"""
The publisher behind this install: one row with the details its public
portal shows (name, about, logo, cover, contact, address,
WhatsApp, accent) and what `/` serves.
"""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import CheckConstraint, Enum, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class HomePage(str, enum.Enum):
    MARKETING = "MARKETING"  # the Aksara Core Network page
    PORTAL = "PORTAL"  # the publisher's list of journals


class PublisherProfile(Base):
    __tablename__ = "publisher_profile"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_publisher_profile_one_row"),
        CheckConstraint(
            "home_page IN ('MARKETING', 'PORTAL')",
            name="ck_publisher_profile_home_page",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    about: Mapped[str | None] = mapped_column(Text, nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    website_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Digits with the country code, as wa.me takes them
    whatsapp: Mapped[str | None] = mapped_column(String(20), nullable=True)
    accent: Mapped[str | None] = mapped_column(String(7), nullable=True)
    home_page: Mapped[HomePage] = mapped_column(
        Enum(HomePage, native_enum=False, length=10),
        nullable=False,
        default=HomePage.MARKETING,
        server_default=HomePage.MARKETING.value,
    )
    # Images are stored at publisher/branding/<id>, re-encoded as WebP.
    logo_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    logo_media_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    logo_width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    logo_height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The photo behind the name at the top of the portal
    cover_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    cover_media_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    cover_width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cover_height: Mapped[int | None] = mapped_column(Integer, nullable=True)
