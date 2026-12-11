"""
ReviewRound and ReviewerAlias (SPEC-peer-review R1, R2; task P1).

A round reviews one submitted version. Its blind mode is copied from the
journal when it starts and never changes (decision 3 of the domain model).
An alias ("Reviewer 2") belongs to a reviewer on a manuscript and stays the
same in every round (SPEC-peer-review decision 3).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ReviewRound(Base):
    __tablename__ = "review_rounds"
    __table_args__ = (
        UniqueConstraint("manuscript_id", "number", name="uq_review_rounds_number"),
        CheckConstraint("number >= 1", name="ck_review_rounds_number_positive"),
        CheckConstraint(
            "blind_mode IN ('SINGLE_BLIND', 'DOUBLE_BLIND')",
            name="ck_review_rounds_blind_mode",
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
    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("manuscript_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    # Frozen at start (domain-model decision 3)
    blind_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    review_copy_file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("files.id", ondelete="SET NULL"), nullable=True
    )
    started_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    closed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Needed when a round is closed with no submitted review (R1)
    close_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reopened_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ReviewerAlias(Base):
    __tablename__ = "reviewer_aliases"
    __table_args__ = (
        UniqueConstraint("manuscript_id", "user_id", name="uq_reviewer_aliases_user"),
        UniqueConstraint("manuscript_id", "number", name="uq_reviewer_aliases_number"),
        CheckConstraint("number >= 1", name="ck_reviewer_aliases_number_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    manuscript_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("manuscripts.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)  # "Reviewer {number}"
