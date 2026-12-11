"""publishing

Revision ID: e4a9c2d7b615
Revises: d8f3a1c6e270
Create Date: 2026-11-18 18:00:00.000000

Task PB1 of tasks/publishing (SPEC-publishing; m2-domain-model decisions
2-4): issues, articles and the frozen copy of their metadata (contributors,
affiliations, texts, references), article_galleys, and files.article_id for
the galley of an article without a manuscript (files M2 delta 2).

The downgrade refuses while any file belongs to an article only, since the
old NOT NULL manuscript_id and version_id would reject it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import context, op

revision: str = "e4a9c2d7b615"
down_revision: str | Sequence[str] | None = "d8f3a1c6e270"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
ORCID_PATTERN = "^[0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{3}[0-9X]$"


def _filled(column: str) -> str:
    return f"({column} IS NOT NULL AND btrim({column}) <> '')"


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            name,
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        )
        for name in ("created_at", "updated_at")
    ]


def _parent(
    table: str, ondelete: str = "CASCADE", name: str | None = None
) -> sa.Column:
    return sa.Column(
        name or f"{table[:-1]}_id",
        UUID,
        sa.ForeignKey(f"{table}.id", ondelete=ondelete),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "issues",
        sa.Column("id", UUID, primary_key=True),
        _parent("journals"),
        sa.Column("volume", sa.Integer(), nullable=True),
        sa.Column("number", sa.String(20), nullable=True),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(500), nullable=True),
        sa.Column("cover_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(10), server_default="DRAFT", nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint("status IN ('DRAFT', 'PUBLISHED')", name="ck_issues_status"),
        sa.CheckConstraint(
            "(status = 'PUBLISHED') = (published_at IS NOT NULL)",
            name="ck_issues_published_at",
        ),
        sa.CheckConstraint("volume IS NULL OR volume > 0", name="ck_issues_volume"),
    )
    op.create_index(
        "uq_issues_journal_volume_number",
        "issues",
        ["journal_id", "volume", "number"],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )

    op.create_table(
        "articles",
        sa.Column("id", UUID, primary_key=True),
        _parent("journals"),
        _parent("issues", ondelete="RESTRICT", name="issue_id"),
        sa.Column(
            "manuscript_id",
            UUID,
            sa.ForeignKey("manuscripts.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), server_default="SCHEDULED", nullable=False),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column("article_type", sa.String(100), nullable=True),
        sa.Column("license_url", sa.String(500), nullable=True),
        sa.Column("doi", sa.String(255), nullable=True),
        sa.Column("doi_registered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_page", sa.String(20), nullable=True),
        sa.Column("last_page", sa.String(20), nullable=True),
        sa.Column("article_number", sa.String(50), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawn_reason", sa.Text(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "source IN ('EDITORIAL', 'MANUAL', 'OJS_IMPORT')", name="ck_articles_source"
        ),
        sa.CheckConstraint(
            "status IN ('SCHEDULED', 'PUBLISHED', 'WITHDRAWN')",
            name="ck_articles_status",
        ),
        sa.CheckConstraint(
            "(source = 'EDITORIAL') = (manuscript_id IS NOT NULL)",
            name="ck_articles_manuscript_iff_editorial",
        ),
        sa.CheckConstraint(
            "status = 'SCHEDULED' OR published_at IS NOT NULL",
            name="ck_articles_published_at",
        ),
        sa.CheckConstraint(
            f"(status = 'WITHDRAWN') = {_filled('withdrawn_reason')}",
            name="ck_articles_withdrawn_reason",
        ),
        sa.CheckConstraint(
            "article_number IS NULL OR (first_page IS NULL AND last_page IS NULL)",
            name="ck_articles_pages_or_number",
        ),
    )
    op.create_index(
        "uq_articles_manuscript",
        "articles",
        ["manuscript_id"],
        unique=True,
        postgresql_where=sa.text("manuscript_id IS NOT NULL"),
    )
    op.create_index(
        "uq_articles_doi",
        "articles",
        [sa.text("lower(doi)")],
        unique=True,
        postgresql_where=sa.text("doi IS NOT NULL"),
    )
    op.create_index("ix_articles_issue_id", "articles", ["issue_id"])
    op.create_index("ix_articles_journal_id", "articles", ["journal_id"])

    op.create_table(
        "article_contributors",
        sa.Column("id", UUID, primary_key=True),
        _parent("articles"),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("given_name", sa.String(200), nullable=True),
        sa.Column("family_name", sa.String(200), nullable=True),
        sa.Column("display_name", sa.String(300), nullable=False),
        sa.Column("orcid_id", sa.String(19), nullable=True),
        sa.Column(
            "orcid_verified", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column(
            "credit_roles", postgresql.JSONB(), server_default="[]", nullable=False
        ),
        sa.Column(
            "is_corresponding", sa.Boolean(), server_default="false", nullable=False
        ),
        *_timestamps(),
        sa.UniqueConstraint(
            "article_id", "position", name="uq_article_contributors_position"
        ),
        sa.CheckConstraint(
            f"orcid_id IS NULL OR orcid_id ~ '{ORCID_PATTERN}'",
            name="ck_article_contributors_orcid",
        ),
    )

    op.create_table(
        "article_contributor_affiliations",
        sa.Column("id", UUID, primary_key=True),
        _parent("article_contributors", name="contributor_id"),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(500), nullable=False),
        sa.Column("ror_id", sa.String(9), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "contributor_id", "position", name="uq_article_affiliations_position"
        ),
    )

    op.create_table(
        "article_texts",
        sa.Column("id", UUID, primary_key=True),
        _parent("articles"),
        sa.Column("language", sa.String(35), nullable=False),
        sa.Column("title", sa.String(500), nullable=True),
        sa.Column("abstract", sa.Text(), nullable=True),
        sa.Column("keywords", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column(
            "machine_translated", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column(
            "ai_run_id",
            UUID,
            sa.ForeignKey("ai_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "approved_by",
            UUID,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("article_id", "language", name="uq_article_texts_language"),
        sa.CheckConstraint(
            "machine_translated OR (approved_at IS NULL AND ai_run_id IS NULL)",
            name="ck_article_texts_translation",
        ),
    )

    op.create_table(
        "article_references",
        sa.Column("id", UUID, primary_key=True),
        _parent("articles"),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("raw", sa.Text(), nullable=False),
        sa.Column("structured", postgresql.JSONB(), nullable=True),
        sa.Column("doi", sa.String(255), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "article_id", "position", name="uq_article_references_position"
        ),
        sa.CheckConstraint(_filled("raw"), name="ck_article_references_raw"),
    )

    # files: the galley of an article without a manuscript (files M2 delta 2)
    op.add_column(
        "files",
        sa.Column(
            "article_id",
            UUID,
            sa.ForeignKey("articles.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.create_index("ix_files_article_id", "files", ["article_id"])
    op.alter_column("files", "manuscript_id", nullable=True)
    op.alter_column("files", "version_id", nullable=True)
    op.create_check_constraint(
        "ck_files_manuscript_or_article",
        "files",
        "(manuscript_id IS NOT NULL AND version_id IS NOT NULL"
        " AND article_id IS NULL)"
        " OR (manuscript_id IS NULL AND version_id IS NULL"
        " AND article_id IS NOT NULL AND stage = 'GALLEY')",
    )

    op.create_table(
        "article_galleys",
        sa.Column("id", UUID, primary_key=True),
        _parent("articles"),
        _parent("files", ondelete="NO ACTION", name="file_id"),
        sa.Column("label", sa.String(50), server_default="PDF", nullable=False),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "linked_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        *_timestamps(),
        sa.UniqueConstraint("article_id", "file_id", name="uq_article_galleys_file"),
    )


def downgrade() -> None:
    if not context.is_offline_mode():
        count = (
            op.get_bind()
            .execute(sa.text("SELECT count(*) FROM files WHERE manuscript_id IS NULL"))
            .scalar_one()
        )
        if count:
            raise RuntimeError(
                f"{count} files belong to articles only; remove them before "
                "downgrading"
            )
    op.drop_table("article_galleys")
    op.drop_constraint("ck_files_manuscript_or_article", "files", type_="check")
    op.alter_column("files", "version_id", nullable=False)
    op.alter_column("files", "manuscript_id", nullable=False)
    op.drop_index("ix_files_article_id", table_name="files")
    op.drop_column("files", "article_id")
    op.drop_table("article_references")
    op.drop_table("article_texts")
    op.drop_table("article_contributor_affiliations")
    op.drop_table("article_contributors")
    op.drop_table("articles")
    op.drop_table("issues")
