import uuid

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class DomainFramework(Base):
    """
    DomainFramework — represent user-configurable evaluation guidelines/criteria sets
    for domain-specific agent review (e.g. LCA, SEM, Clinical Trials).
    """

    __tablename__ = "domain_frameworks"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )
    journal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    reference_standard: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )  # e.g., "ISO 14040"

    # Relationships
    criteria = relationship(
        "DomainCriterion",
        back_populates="framework",
        cascade="all, delete-orphan",
        order_by="DomainCriterion.sort_order.asc()",
    )

    def __repr__(self) -> str:
        return f"<DomainFramework id={self.id} name={self.name}>"


class DomainCriterion(Base):
    """
    DomainCriterion — represents an individual checklist rule item in a DomainFramework.
    """

    __tablename__ = "domain_criteria"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )
    framework_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("domain_frameworks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    label: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    severity: Mapped[str] = mapped_column(
        String(50), nullable=False, server_default="major"
    )  # 'major', 'minor', 'informational'
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    # Relationships
    framework = relationship("DomainFramework", back_populates="criteria")

    def __repr__(self) -> str:
        return f"<DomainCriterion id={self.id} label={self.label} framework_id={self.framework_id}>"
