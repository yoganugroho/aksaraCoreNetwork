"""
AIJob model — tracks AI pipeline runs against manuscripts.
Stores job type, status, result payload (JSONB), and token usage.
"""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import JSON, Enum, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class AIJobType(str, enum.Enum):
    """Types of AI pipeline jobs."""

    METADATA_EXTRACT = "METADATA_EXTRACT"  # Title, abstract, keywords from PDF
    FULL_REVIEW = "FULL_REVIEW"  # Comprehensive AI peer review
    TRIAGE = "TRIAGE"  # Scope/Format/Spam check (Phase 2)
    REVIEWER_MATCH = "REVIEWER_MATCH"  # Semantic reviewer matching (Phase 3)


class AIJobStatus(str, enum.Enum):
    """AI job lifecycle states."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class AIJob(Base):
    """
    AIJob — a single AI pipeline execution.

    The `result` JSONB field stores the full structured output from the AI,
    e.g. for FULL_REVIEW:
    {
        "strengths": [...],
        "weaknesses": [...],
        "major_comments": [...],
        "minor_comments": [...],
        "recommendation": "accept|minor_revision|major_revision|reject",
        "scores": {"methodology": 7, "novelty": 6, ...},
        "summary": "...",
        "provider": "openai",
        "model": "gpt-4o"
    }
    """

    __tablename__ = "ai_jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )
    manuscript_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("manuscripts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_type: Mapped[AIJobType] = mapped_column(
        Enum(AIJobType, name="ai_job_type_enum"),
        nullable=False,
    )
    status: Mapped[AIJobStatus] = mapped_column(
        Enum(AIJobStatus, name="ai_job_status_enum"),
        nullable=False,
        default=AIJobStatus.PENDING,
    )

    # A reviewer's review-assistant job: never shown to the manuscript's
    # owner (SPEC-peer-review AI; migration e3f9b1c7d204)
    assignment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "review_assignments.id",
            ondelete="CASCADE",
            name="fk_ai_jobs_assignment_id",
        ),
        nullable=True,
        index=True,
    )

    # AI provider details
    provider: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )  # "openai", "anthropic"
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)  # "gpt-4o"

    # Structured output from AI
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Cost tracking
    cost_tokens_input: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_tokens_output: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Error details (when status=FAILED)
    error_message: Mapped[str | None] = mapped_column(String(2000), nullable=True)

    # Relationships
    manuscript: Mapped[Manuscript] = relationship(  # noqa: F821
        "Manuscript",
        back_populates="ai_jobs",
    )

    def __repr__(self) -> str:
        return f"<AIJob id={self.id} type={self.job_type} status={self.status}>"
