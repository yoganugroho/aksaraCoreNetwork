"""
ManuscriptVersion — the minimal table `files` needs (SPEC-files R6).

`submissions` (M1-8) owns and extends it. A version with no submitted_at is a
draft: its files can still be added and removed.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ManuscriptVersion(Base):
    __tablename__ = "manuscript_versions"
    __table_args__ = (
        UniqueConstraint(
            "manuscript_id", "number", name="uq_manuscript_versions_manuscript_number"
        ),
        CheckConstraint("number >= 1", name="ck_manuscript_versions_number_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    manuscript_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("manuscripts.id", ondelete="CASCADE"),
        nullable=False,
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # What was submitted: texts, contributors, declarations, references and the
    # license agreed. Written once at submit, never updated (SPEC-submissions R7).
    snapshot: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    def __repr__(self) -> str:
        return f"<ManuscriptVersion {self.manuscript_id} v{self.number}>"
