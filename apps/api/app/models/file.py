"""
File — one stored file of a manuscript version (SPEC-files R1, R4).

A row and its stored object never change; replacing a file adds a row. The
anonymization columns are used by review copies and derived attachments.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class FileStage(str, enum.Enum):
    SUBMISSION = "SUBMISSION"
    SUPPLEMENT = "SUPPLEMENT"
    REVIEW_COPY = "REVIEW_COPY"  # created only by create_review_copy
    REVIEW_ATTACHMENT = "REVIEW_ATTACHMENT"
    DECISION_ATTACHMENT = "DECISION_ATTACHMENT"
    # Production, on the accepted version (files M2 delta 1)
    COPYEDIT = "COPYEDIT"
    GALLEY = "GALLEY"


class FileComponent(str, enum.Enum):
    """What a SUBMISSION file is."""

    MANUSCRIPT = "MANUSCRIPT"
    BLINDED_MANUSCRIPT = "BLINDED_MANUSCRIPT"
    TITLE_PAGE = "TITLE_PAGE"
    # A revision's answer to the reviews (SPEC-decisions R5); staff and author only.
    RESPONSE_TO_REVIEWERS = "RESPONSE_TO_REVIEWERS"


class AnonStatus(str, enum.Enum):
    NOT_REQUIRED = "NOT_REQUIRED"  # single-blind
    PENDING = "PENDING"
    CLEAN = "CLEAN"
    HITS = "HITS"
    NOT_SCANNED = "NOT_SCANNED"  # no text layer
    FAILED = "FAILED"


class File(Base):
    __tablename__ = "files"
    __table_args__ = (
        CheckConstraint(
            "component IS NULL OR stage = 'SUBMISSION'",
            name="ck_files_component_only_on_submission",
        ),
        # A manuscript's file, or the galley of an article with no manuscript
        # (files M2 delta 2: hand-entered and imported articles)
        CheckConstraint(
            "(manuscript_id IS NOT NULL AND version_id IS NOT NULL"
            " AND article_id IS NULL)"
            " OR (manuscript_id IS NULL AND version_id IS NULL"
            " AND article_id IS NOT NULL AND stage = 'GALLEY')",
            name="ck_files_manuscript_or_article",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Both empty only for an article's own galley (article_id)
    manuscript_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("manuscripts.id", ondelete="CASCADE"),
        nullable=True,
    )
    version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("manuscript_versions.id", ondelete="CASCADE"),
        nullable=True,
    )
    article_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=True,
    )
    stage: Mapped[FileStage] = mapped_column(
        Enum(FileStage, name="file_stage_enum"), nullable=False
    )
    component: Mapped[FileComponent | None] = mapped_column(
        Enum(FileComponent, name="file_component_enum"), nullable=True
    )
    # journals/{journal_id}/{file_id}, or the Phase 0 key for personal files
    storage_key: Mapped[str] = mapped_column(String(1000), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    # Empty for Phase 0 rows the backfill couldn't know
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    media_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # The file a review copy or stripped attachment was made from
    derived_from_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("files.id"), nullable=True
    )
    frozen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Review copies and derived attachments (R4)
    anon_status: Mapped[AnonStatus | None] = mapped_column(
        Enum(AnonStatus, name="file_anon_status_enum"), nullable=True
    )
    anon_report: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    def __repr__(self) -> str:
        return f"<File {self.id} {self.stage}>"


Index("ix_files_manuscript_id", File.manuscript_id)
Index("ix_files_version_id", File.version_id)
Index("ix_files_article_id", File.article_id)
