"""
SubmissionCounter — the last manuscript number given in a journal
(SPEC-submissions decision 4). Locked FOR UPDATE at submit, so two
submissions never get the same number.
"""

from __future__ import annotations

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class SubmissionCounter(Base):
    __tablename__ = "submission_counters"
    __table_args__ = (
        CheckConstraint("last_number >= 0", name="ck_submission_counters_non_negative"),
    )

    journal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("journals.id"), primary_key=True
    )
    last_number: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
