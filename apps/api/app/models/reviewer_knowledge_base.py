import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class ReviewerKnowledgeBase(Base):
    """
    ReviewerKnowledgeBase — metadata for uploaded journal/reviewer guidelines docs.
    Supports both journal-scoped (original) and user-scoped (Phase 0) documents.
    """

    __tablename__ = "reviewer_knowledge_base"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )

    # ── Original columns (journal-scoped) ──
    journal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    category: Mapped[str] = mapped_column(
        String(100), nullable=False, default="general"
    )
    original_filename: Mapped[str] = mapped_column(
        String(255), nullable=False, default=""
    )
    file_path: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # ── New columns (user-scoped, migration f8b2c1a4d923) ──
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str | None] = mapped_column(
        String(100), nullable=True, server_default="upload"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )

    # Relationships
    chunks = relationship(
        "ReviewerKnowledgeBaseChunk",
        back_populates="file",
        cascade="all, delete-orphan",
        order_by="ReviewerKnowledgeBaseChunk.chunk_index.asc()",
    )

    def __repr__(self) -> str:
        return f"<ReviewerKnowledgeBase id={self.id} name={self.name or self.original_filename}>"


# Aliases for convenience
ReviewerKB = ReviewerKnowledgeBase


class ReviewerKnowledgeBaseChunk(Base):
    """
    ReviewerKnowledgeBaseChunk — individual parsed text chunks and vectors for RAG.
    """

    __tablename__ = "reviewer_knowledge_base_chunks"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )

    # ── Original column ──
    file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("reviewer_knowledge_base.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1536), nullable=True)

    # ── New columns (migration f8b2c1a4d923) ──
    kb_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    token_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Relationships
    file = relationship("ReviewerKnowledgeBase", back_populates="chunks")

    @property
    def kb(self):
        """Alias for file relationship (used by RAG retrieval)."""
        return self.file

    def __repr__(self) -> str:
        return f"<ReviewerKnowledgeBaseChunk id={self.id} file_id={self.file_id} index={self.chunk_index}>"


# Alias
ReviewerKBChunk = ReviewerKnowledgeBaseChunk
