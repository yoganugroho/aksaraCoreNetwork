"""
Manuscript model — Phase 0 (PDF upload + AI review tracking).
Extends to full multi-version workflow in Phase 1.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class ManuscriptStatus(str, enum.Enum):
    """Manuscript lifecycle states for Phase 0."""

    UPLOADED = "UPLOADED"  # File stored, awaiting AI review
    PROCESSING = "PROCESSING"  # AI pipeline in progress
    REVIEWED = "REVIEWED"  # AI review complete
    FAILED = "FAILED"  # AI pipeline failed


class EditorialState(str, enum.Enum):
    """Where a journal manuscript is in the editorial workflow (capability map).

    `editorial-workflow` (M1-9) owns the column; until then `submissions`
    writes only DRAFT, SUBMITTED and WITHDRAWN. NULL for personal mode.
    """

    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    DESK_REVIEW = "DESK_REVIEW"
    DESK_REJECTED = "DESK_REJECTED"
    RETURNED_TO_AUTHOR = "RETURNED_TO_AUTHOR"
    UNDER_REVIEW = "UNDER_REVIEW"
    AWAITING_DECISION = "AWAITING_DECISION"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    REVISION_REQUESTED = "REVISION_REQUESTED"
    WITHDRAWN = "WITHDRAWN"
    # After acceptance (editorial-workflow M2 delta 1)
    IN_COPYEDIT = "IN_COPYEDIT"
    IN_PRODUCTION = "IN_PRODUCTION"
    SCHEDULED = "SCHEDULED"
    PUBLISHED = "PUBLISHED"


_STATES = ", ".join(f"'{s.value}'" for s in EditorialState)


class Manuscript(Base):
    """
    Manuscript — represents a single submitted PDF.
    Phase 0: one author uploads one PDF → AI reviews it.
    Phase 1: adds journal_id, co-authors, versioning.
    """

    __tablename__ = "manuscripts"
    __table_args__ = (
        UniqueConstraint("journal_id", "number", name="uq_manuscripts_journal_number"),
        CheckConstraint(
            f"editorial_state IN ({_STATES})", name="ck_manuscripts_editorial_state"
        ),
        # A journal manuscript always has a state; a personal one never does.
        CheckConstraint(
            "(journal_id IS NULL) = (editorial_state IS NULL)",
            name="ck_manuscripts_state_iff_journal",
        ),
        CheckConstraint("number >= 1", name="ck_manuscripts_number_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Empty in personal mode. Only `submissions` (M1-8) sets it; a journal
    # that has manuscripts can't be deleted (no ON DELETE).
    journal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("journals.id"), nullable=True
    )

    # Metadata (auto-filled by AI in Phase 0.4; user can correct later)
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    abstract: Mapped[str | None] = mapped_column(Text, nullable=True)
    keywords: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    authors: Mapped[list[dict] | None] = mapped_column(JSONB, nullable=True)

    # File storage
    # Path format: manuscripts/{owner_id}/{manuscript_id}/{filename}
    file_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # ── SPEC-submissions (M1-8): the submission record ────────────────────
    # Per-journal sequence, given at first submission (decision 4).
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    editorial_state: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # The editable current set; each submitted version keeps a snapshot.
    reference_list: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    cover_letter: Mapped[str | None] = mapped_column(Text, nullable=True)
    declarations: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    response_to_reviewers: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_consent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ai_consent_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    license_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # R8: set when the submitter withdraws; the reason is shown to staff.
    withdrawn_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    withdrawal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # AI job state (Phase 0; `ai-assist` owns it)
    status: Mapped[ManuscriptStatus] = mapped_column(
        Enum(ManuscriptStatus, name="manuscript_status_enum"),
        nullable=False,
        default=ManuscriptStatus.UPLOADED,
    )

    # Relationships
    owner: Mapped[User] = relationship(  # noqa: F821
        "User",
        foreign_keys=[owner_id],
        lazy="select",
    )
    ai_jobs: Mapped[list[AIJob]] = relationship(  # noqa: F821
        "AIJob",
        back_populates="manuscript",
        cascade="all, delete-orphan",
        order_by="AIJob.created_at.desc()",
    )
    sections: Mapped[list[ManuscriptSection]] = relationship(  # noqa: F821
        "ManuscriptSection",
        back_populates="manuscript",
        cascade="all, delete-orphan",
        order_by="ManuscriptSection.created_at.asc()",
    )
    comments: Mapped[list[ReviewComment]] = relationship(  # noqa: F821
        "ReviewComment",
        back_populates="manuscript",
        cascade="all, delete-orphan",
        order_by="ReviewComment.created_at.asc()",
    )

    def __repr__(self) -> str:
        return f"<Manuscript id={self.id} status={self.status}>"


Index("ix_manuscripts_journal_id", Manuscript.journal_id)
