import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class ReviewerMemory(Base):
    """
    ReviewerMemory — stores reviewer preferences and comment usage history
    to customize/weight AI reviewer outputs over time.
    """

    __tablename__ = "reviewer_memory"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )

    # ── Original column (migration e74a8b19330a) ──
    reviewer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    pattern_type: Mapped[str] = mapped_column(
        String(100), nullable=False, default="general"
    )
    pattern_value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    frequency: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    last_seen: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # ── New columns (migration f8b2c1a4d923) ──
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )
    memory_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    importance: Mapped[int] = mapped_column(Integer, nullable=False, server_default="5")

    # Relationships
    reviewer = relationship(
        "User", back_populates="reviewer_memories", foreign_keys=[reviewer_id]
    )

    def __repr__(self) -> str:
        return f"<ReviewerMemory id={self.id} reviewer_id={self.reviewer_id} type={self.pattern_type}>"
