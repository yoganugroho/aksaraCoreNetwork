from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class User(Base):
    """User model — matches [SYSTEM CONTEXT] users table definition."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )
    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        nullable=False,
        index=True,
    )
    hashed_password: Mapped[str] = mapped_column(Text, nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    orcid_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    affiliation: Mapped[str | None] = mapped_column(String(500), nullable=True)
    expertise_keywords: Mapped[list[str]] = mapped_column(
        ARRAY(Text),
        nullable=False,
        default=list,
        server_default="{}",
    )
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # The web interface language the person chose (tasks/web-i18n L4); none
    # means English. Only an installed language pack's locale is accepted.
    ui_language: Mapped[str | None] = mapped_column(String(35), nullable=True)
    # Tokens issued before this are rejected: "sign out everywhere"
    # (SPEC-identity R1). Set on password reset.
    tokens_valid_after: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Relationships
    memberships: Mapped[list[JournalMembership]] = relationship(  # noqa: F821
        "JournalMembership",
        back_populates="user",
        cascade="all, delete-orphan",
        # journal_memberships has two FKs to users (user_id, added_by_id)
        foreign_keys="JournalMembership.user_id",
    )
    manuscripts: Mapped[list[Manuscript]] = relationship(  # noqa: F821
        "Manuscript",
        foreign_keys="Manuscript.owner_id",
        back_populates="owner",
        cascade="all, delete-orphan",
    )
    ai_provider_configs: Mapped[list[AIProviderConfig]] = relationship(  # noqa: F821
        "AIProviderConfig",
        back_populates="owner",
        cascade="all, delete-orphan",
    )
    reviewer_actions: Mapped[list[ReviewerAction]] = relationship(  # noqa: F821
        "ReviewerAction",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    reviewer_memories: Mapped[list[ReviewerMemory]] = relationship(  # noqa: F821
        "ReviewerMemory",
        back_populates="reviewer",
        cascade="all, delete-orphan",
        # reviewer_memory has two FKs to users (reviewer_id, legacy user_id)
        foreign_keys="ReviewerMemory.reviewer_id",
    )

    __table_args__ = (
        # One account per ORCID iD (SPEC-identity R4); set only by a
        # completed ORCID callback.
        Index("ix_users_orcid_id", "orcid_id", unique=True),
    )

    def __repr__(self) -> str:
        return f"<User id={self.id} email={self.email}>"
