import uuid

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class ReviewerAction(Base):
    """
    ReviewerAction — tracks user interactions with AI comments (Keep, Discard, Modify)
    to build reviewer memory and history.
    """

    __tablename__ = "reviewer_actions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    comment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("review_comments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    action: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # 'keep', 'discard', 'modify'
    original_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    edited_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Relationships
    user = relationship("User", back_populates="reviewer_actions")
    comment = relationship("ReviewComment", back_populates="actions")

    def __repr__(self) -> str:
        return (
            f"<ReviewerAction id={self.id} action={self.action} user_id={self.user_id}>"
        )
