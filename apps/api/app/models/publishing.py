"""
Issues and articles — the version of record (SPEC-publishing R1-R5;
m2-domain-model decisions 2-4; tasks/publishing PB1).

An article is its own row with a frozen copy of the accepted version's
metadata: contributors and their affiliations, texts per language and
references. It links to a manuscript only when it came through the editorial
path (`source = EDITORIAL`). Articles are never hard-deleted once published
(withdrawn instead); a scheduled article that was never public can be.
Contributors have no email: this is the public record.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

ORCID_PATTERN = "^[0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{3}[0-9X]$"


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _parent(table: str, ondelete: str = "CASCADE") -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{table}.id", ondelete=ondelete), nullable=False
    )


def _filled(column: str) -> str:
    return f"({column} IS NOT NULL AND btrim({column}) <> '')"


class Issue(Base):
    __tablename__ = "issues"
    __table_args__ = (
        CheckConstraint("status IN ('DRAFT', 'PUBLISHED')", name="ck_issues_status"),
        CheckConstraint(
            "(status = 'PUBLISHED') = (published_at IS NOT NULL)",
            name="ck_issues_published_at",
        ),
        CheckConstraint("volume IS NULL OR volume > 0", name="ck_issues_volume"),
        # OJS issues may have no volume or no number; NULLs count as equal
        Index(
            "uq_issues_journal_volume_number",
            "journal_id",
            "volume",
            "number",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    journal_id: Mapped[uuid.UUID] = _parent("journals")
    volume: Mapped[int | None] = mapped_column(Integer, nullable=True)
    number: Mapped[str | None] = mapped_column(String(20), nullable=True)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cover_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="DRAFT", server_default="DRAFT"
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Article(Base):
    __tablename__ = "articles"
    __table_args__ = (
        CheckConstraint(
            "source IN ('EDITORIAL', 'MANUAL', 'OJS_IMPORT', 'SHEET_IMPORT')",
            name="ck_articles_source",
        ),
        CheckConstraint(
            "status IN ('SCHEDULED', 'PUBLISHED', 'WITHDRAWN')",
            name="ck_articles_status",
        ),
        # Only the editorial path links a manuscript (domain-model decision 2)
        CheckConstraint(
            "(source = 'EDITORIAL') = (manuscript_id IS NOT NULL)",
            name="ck_articles_manuscript_iff_editorial",
        ),
        CheckConstraint(
            "status = 'SCHEDULED' OR published_at IS NOT NULL",
            name="ck_articles_published_at",
        ),
        CheckConstraint(
            f"(status = 'WITHDRAWN') = {_filled('withdrawn_reason')}",
            name="ck_articles_withdrawn_reason",
        ),
        # Pages or an article number (e-location id), not both (decided 2026-11-18)
        CheckConstraint(
            "article_number IS NULL OR (first_page IS NULL AND last_page IS NULL)",
            name="ck_articles_pages_or_number",
        ),
        Index(
            "uq_articles_manuscript",
            "manuscript_id",
            unique=True,
            postgresql_where=text("manuscript_id IS NOT NULL"),
        ),
        # DOIs are case-insensitive
        Index(
            "uq_articles_doi",
            text("lower(doi)"),
            unique=True,
            postgresql_where=text("doi IS NOT NULL"),
        ),
        Index("ix_articles_issue_id", "issue_id"),
        Index("ix_articles_journal_id", "journal_id"),
    )

    id: Mapped[uuid.UUID] = _id()
    journal_id: Mapped[uuid.UUID] = _parent("journals")
    # An article stays in its issue; an issue with articles can't be deleted
    issue_id: Mapped[uuid.UUID] = _parent("issues", ondelete="RESTRICT")
    # A published article keeps its manuscript from being deleted
    manuscript_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("manuscripts.id", ondelete="RESTRICT"),
        nullable=True,
    )
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="SCHEDULED", server_default="SCHEDULED"
    )
    position: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Free text until journal-setup has sections (plan, "Article type")
    article_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    license_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    doi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Set through publishing by `indexing` once Crossref accepts a deposit;
    # the DOI can't change after that (R3)
    doi_registered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    first_page: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_page: Mapped[str | None] = mapped_column(String(20), nullable=True)
    article_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    withdrawn_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    withdrawn_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class ArticleContributor(Base):
    __tablename__ = "article_contributors"
    __table_args__ = (
        UniqueConstraint(
            "article_id", "position", name="uq_article_contributors_position"
        ),
        CheckConstraint(
            f"orcid_id IS NULL OR orcid_id ~ '{ORCID_PATTERN}'",
            name="ck_article_contributors_orcid",
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    article_id: Mapped[uuid.UUID] = _parent("articles")
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    given_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    family_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    display_name: Mapped[str] = mapped_column(String(300), nullable=False)
    # The bare iD; the URL is built on output
    orcid_id: Mapped[str | None] = mapped_column(String(19), nullable=True)
    orcid_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    credit_roles: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    is_corresponding: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )


class ArticleContributorAffiliation(Base):
    __tablename__ = "article_contributor_affiliations"
    __table_args__ = (
        UniqueConstraint(
            "contributor_id", "position", name="uq_article_affiliations_position"
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    contributor_id: Mapped[uuid.UUID] = _parent("article_contributors")
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    ror_id: Mapped[str | None] = mapped_column(String(9), nullable=True)


class ArticleText(Base):
    __tablename__ = "article_texts"
    __table_args__ = (
        UniqueConstraint("article_id", "language", name="uq_article_texts_language"),
        # Approval and a run belong to machine-translated texts only (decision 9)
        CheckConstraint(
            "machine_translated OR (approved_at IS NULL AND ai_run_id IS NULL)",
            name="ck_article_texts_translation",
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    article_id: Mapped[uuid.UUID] = _parent("articles")
    language: Mapped[str] = mapped_column(String(35), nullable=False)
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    abstract: Mapped[str | None] = mapped_column(Text, nullable=True)
    keywords: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    machine_translated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    ai_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_runs.id", ondelete="SET NULL"), nullable=True
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ArticleReference(Base):
    __tablename__ = "article_references"
    __table_args__ = (
        UniqueConstraint(
            "article_id", "position", name="uq_article_references_position"
        ),
        CheckConstraint(_filled("raw"), name="ck_article_references_raw"),
    )

    id: Mapped[uuid.UUID] = _id()
    article_id: Mapped[uuid.UUID] = _parent("articles")
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    raw: Mapped[str] = mapped_column(Text, nullable=False)
    # Accepted fields from REFERENCE_STRUCTURING (PB9): authors, title,
    # container, year, volume, pages
    structured: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    doi: Mapped[str | None] = mapped_column(String(255), nullable=True)


class ArticleGalley(Base):
    """What makes a GALLEY file public: linked here to a published article."""

    __tablename__ = "article_galleys"
    __table_args__ = (
        UniqueConstraint("article_id", "file_id", name="uq_article_galleys_file"),
    )

    id: Mapped[uuid.UUID] = _id()
    article_id: Mapped[uuid.UUID] = _parent("articles")
    # NO ACTION (checked at the end of the statement), so deleting a manual
    # article can cascade to both this link and its own galley file
    file_id: Mapped[uuid.UUID] = _parent("files", ondelete="NO ACTION")
    label: Mapped[str] = mapped_column(
        String(50), nullable=False, default="PDF", server_default="PDF"
    )
    position: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
