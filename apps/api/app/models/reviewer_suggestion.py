"""
ReviewerSuggestion — a reviewer the author suggests or asks to exclude
(SPEC-submissions R1, journal toggle). Editors only; never shown to reviewers.
"""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import CheckConstraint, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class SuggestionKind(str, enum.Enum):
    SUGGESTED = "SUGGESTED"
    EXCLUDED = "EXCLUDED"


class ReviewerSuggestion(Base):
    __tablename__ = "reviewer_suggestions"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('SUGGESTED', 'EXCLUDED')", name="ck_reviewer_suggestions_kind"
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
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
