"""
DepositAttempt — one try at sending an article to Crossref or DOAJ
(tasks/indexing X11, X12). Owned by `indexing`. The latest row per article
and target is what the editor's status badge shows (X14).

    PENDING → SUBMITTED → REGISTERED | FAILED

`event_id` is the publishing event that started it (none for a manual
deposit); it is unique per target, so a twice-delivered event makes one
attempt. `remote_id` is Crossref's file name for the submission (used to
fetch its result) or DOAJ's article id.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class DepositAttempt(Base):
    __tablename__ = "deposit_attempts"
    __table_args__ = (
        CheckConstraint(
            "target IN ('CROSSREF', 'DOAJ')", name="ck_deposit_attempts_target"
        ),
        CheckConstraint(
            "status IN ('PENDING', 'SUBMITTED', 'REGISTERED', 'FAILED')",
            name="ck_deposit_attempts_status",
        ),
        Index(
            "uq_deposit_attempts_event",
            "target",
            "event_id",
            unique=True,
            postgresql_where=text("event_id IS NOT NULL"),
        ),
        Index("ix_deposit_attempts_article", "article_id", "target", "created_at"),
        Index(
            "ix_deposit_attempts_submitted",
            "submitted_at",
            postgresql_where=text("status = 'SUBMITTED'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    article_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=False,
    )
    target: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="PENDING", server_default="PENDING"
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    doi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    remote_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # What was sent, without credentials: batch id, DOI, schema version
    request_summary: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    # Problems for the manager: pre-flight messages or the remote's own words
    messages: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    # The remote's raw response (submission log), verbatim
    response_log: Mapped[str | None] = mapped_column(Text, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
