"""
Contributor — one author of a manuscript, in order, with affiliations
(SPEC-submissions R4). Replaces the Phase 0 `manuscripts.authors` JSONB.
"""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class Confirmation(str, enum.Enum):
    """Co-author confirmation (R5); NULL when the journal doesn't ask for it."""

    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    DECLINED = "DECLINED"


class Contributor(Base):
    __tablename__ = "contributors"
    __table_args__ = (
        UniqueConstraint("manuscript_id", "position", name="uq_contributors_position"),
        CheckConstraint("position >= 1", name="ck_contributors_position_positive"),
        CheckConstraint(
            "confirmation IN ('PENDING', 'CONFIRMED', 'DECLINED')",
            name="ck_contributors_confirmation",
        ),
        # At most one corresponding author; "exactly one" is a submit check.
        Index(
            "uq_contributors_one_corresponding",
            "manuscript_id",
            unique=True,
            postgresql_where=text("is_corresponding"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    manuscript_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("manuscripts.id", ondelete="CASCADE"),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    given_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    family_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    display_name: Mapped[str] = mapped_column(String(300), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    orcid_id: Mapped[str | None] = mapped_column(String(19), nullable=True)
    # True only when the iD equals the linked account's ORCID-sign-in iD.
    orcid_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    credit_roles: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    is_corresponding: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    confirmation: Mapped[str | None] = mapped_column(String(10), nullable=True)

    affiliations: Mapped[list[ContributorAffiliation]] = relationship(
        "ContributorAffiliation",
        cascade="all, delete-orphan",
        order_by="ContributorAffiliation.position",
        lazy="selectin",
    )


class ContributorAffiliation(Base):
    __tablename__ = "contributor_affiliations"
    __table_args__ = (
        UniqueConstraint(
            "contributor_id", "position", name="uq_contributor_affiliations_position"
        ),
        CheckConstraint(
            "position >= 1", name="ck_contributor_affiliations_position_positive"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    contributor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("contributors.id", ondelete="CASCADE"),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    ror_id: Mapped[str | None] = mapped_column(String(9), nullable=True)
