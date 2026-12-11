from __future__ import annotations

import enum
import uuid

from sqlalchemy import CheckConstraint, Enum, ForeignKey, Index, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class RoleEnum(str, enum.Enum):
    """Role enum matching [SYSTEM CONTEXT] journal_memberships.role."""

    SUPER_ADMIN = "SUPER_ADMIN"
    PUBLISHER_ADMIN = "PUBLISHER_ADMIN"
    JOURNAL_MANAGER = "JOURNAL_MANAGER"
    EDITOR_IN_CHIEF = "EDITOR_IN_CHIEF"
    ASSOCIATE_EDITOR = "ASSOCIATE_EDITOR"
    REVIEWER = "REVIEWER"
    AUTHOR = "AUTHOR"


class JournalMembership(Base):
    """
    Journal membership table.
    Links users to journals with a specific role.

    journal_id is NULL only for platform-wide roles (SUPER_ADMIN); every
    other role belongs to exactly one journal. The constraints below mirror
    migration b7e2d9a41c06 so create_all-built test databases enforce the
    same rules as migrated ones.
    """

    __tablename__ = "journal_memberships"
    __table_args__ = (
        CheckConstraint(
            "(journal_id IS NULL) = (role = 'SUPER_ADMIN')",
            name="ck_journal_memberships_platform_role",
        ),
        Index(
            "uq_journal_memberships_journal_role",
            "user_id",
            "journal_id",
            "role",
            unique=True,
            postgresql_where=text("journal_id IS NOT NULL"),
        ),
        Index(
            "uq_journal_memberships_platform_role",
            "user_id",
            unique=True,
            postgresql_where=text("journal_id IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )
    journal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "journals.id",
            ondelete="CASCADE",
            name="fk_journal_memberships_journal_id",
        ),
        nullable=True,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[RoleEnum] = mapped_column(
        Enum(RoleEnum, name="role_enum"),
        nullable=False,
    )
    # Who granted this role; kept (as NULL) if that user is deleted.
    added_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "users.id",
            ondelete="SET NULL",
            name="fk_journal_memberships_added_by_id",
        ),
        nullable=True,
    )

    # Relationships
    journal: Mapped[Journal | None] = relationship("Journal")  # noqa: F821
    user: Mapped[User] = relationship(  # noqa: F821
        "User", back_populates="memberships", foreign_keys=[user_id]
    )

    def __repr__(self) -> str:
        return f"<JournalMembership user={self.user_id} role={self.role}>"
