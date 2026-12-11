"""
Review — the structured review of one assignment (SPEC-peer-review R5; task
P1). A draft while `submitted_at` is empty; frozen once submitted. Reviewer
attachments are `files` rows with stage REVIEW_ATTACHMENT.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (
        CheckConstraint(
            "recommendation IN ('ACCEPT', 'MINOR_REVISION', 'MAJOR_REVISION', 'REJECT')",
            name="ck_reviews_recommendation",
        ),
        # A submitted review has a recommendation
        CheckConstraint(
            "submitted_at IS NULL OR recommendation IS NOT NULL",
            name="ck_reviews_submitted_has_recommendation",
        ),
        # One current review per assignment; a review replaced after "Ask for
        # one revision" (SPEC-pool-connector R5) stays, frozen, beside it
        Index(
            "uq_reviews_current_per_assignment",
            "assignment_id",
            unique=True,
            postgresql_where=text("replaced_by_id IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # One current review per assignment (the index above)
    assignment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("review_assignments.id", ondelete="CASCADE"),
        nullable=False,
    )
    recommendation: Mapped[str | None] = mapped_column(Text, nullable=True)
    comments_to_author: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Never in any author view (R5)
    confidential_comments: Mapped[str | None] = mapped_column(Text, nullable=True)
    answers: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    # A kept review-assistant comment sets it (decision 6)
    assistant_used: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The one replacement after "Ask for one revision" on a pool review
    # (SPEC-pool-connector R5): this review stays frozen in history and the
    # replacement goes into the decision. Deferred, so the first can point at
    # the replacement before it's written (reviews.reopen_for_replacement).
    replaced_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "reviews.id", ondelete="SET NULL", deferrable=True, initially="DEFERRED"
        ),
        nullable=True,
    )
