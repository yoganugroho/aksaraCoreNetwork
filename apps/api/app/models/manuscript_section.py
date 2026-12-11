import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class ManuscriptSection(Base):
    """
    ManuscriptSection — stores parsed text sections from a manuscript PDF.
    """

    __tablename__ = "manuscript_sections"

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

    # The file the section was extracted from (SPEC-ai-gateway R2 rule 7)
    file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "files.id", ondelete="CASCADE", name="fk_manuscript_sections_file_id"
        ),
        nullable=True,
        index=True,
    )

    type: Mapped[str] = mapped_column(String(100), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    word_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detection_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Embedding vector for semantic search
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1536), nullable=True)

    # Relationships
    manuscript = relationship("Manuscript", back_populates="sections")

    def __repr__(self) -> str:
        return f"<ManuscriptSection id={self.id} type={self.type} manuscript_id={self.manuscript_id}>"
