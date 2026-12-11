"""
ReviewAssignment — one invitation to review in a round, and what came of it
(SPEC-peer-review R2, R3; task P1). Its id is the `assignment_key` events
carry, so a reviewer's timeline shows only their own assignment.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AssignmentStatus(str, enum.Enum):
    INVITED = "INVITED"
    ACCEPTED = "ACCEPTED"
    DECLINED = "DECLINED"
    SUBMITTED = "SUBMITTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


_STATUSES = ", ".join(f"'{s.value}'" for s in AssignmentStatus)
# An invitation still in play: a second one to the same address is refused.
ACTIVE = "status IN ('INVITED', 'ACCEPTED', 'SUBMITTED')"


class ReviewAssignment(Base):
    __tablename__ = "review_assignments"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({_STATUSES})", name="ck_review_assignments_status"
        ),
        CheckConstraint("reminders_sent >= 0", name="ck_review_assignments_reminders"),
        # Accepted or later means someone took it on
        CheckConstraint(
            "status NOT IN ('ACCEPTED', 'SUBMITTED') OR user_id IS NOT NULL",
            name="ck_review_assignments_user_when_accepted",
        ),
        Index(
            "uq_review_assignments_active_email",
            "round_id",
            text("lower(invited_email)"),
            unique=True,
            postgresql_where=text(ACTIVE),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    round_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("review_rounds.id", ondelete="CASCADE"),
        nullable=False,
    )
    invited_email: Mapped[str] = mapped_column(String(320), nullable=False)
    invited_name: Mapped[str] = mapped_column(String(300), nullable=False)
    # Set when the invitation is accepted
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        default=AssignmentStatus.INVITED.value,
        server_default=AssignmentStatus.INVITED.value,
    )
    invited_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    invited_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    responded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    editor_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    decline_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggested_alternate: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Reminders (R3): how many went out, and when the last one did
    reminders_sent: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    last_reminded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # A reviewer from the ARN pool (SPEC-pool-connector R4): the job this
    # invitation came from. Round 2's re-invitation carries the same one (R5)
    # The editor's reason for the one replacement review (pool-connector R5),
    # shown to the reviewer
    revision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    pool_job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("pool_jobs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
