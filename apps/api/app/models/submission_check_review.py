"""
SubmissionCheckReview — the handling editor's keep or discard for each flag
of one submission-check run (SPEC-editorial-workflow AI section, task W5).
The flags themselves are the run's output in the ledger; the run's
disposition is derived from these choices. `created_at` is when it was reviewed.
"""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class SubmissionCheckReview(Base):
    __tablename__ = "submission_check_reviews"

    # One review per run.
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ai_runs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # "keep" or "discard", one per flag, in the flags' order
    choices: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
