"""ojs import

Revision ID: c4f8a2d6e391
Revises: b7e2c4a9d158
Create Date: 2026-11-19 10:00:00.000000

Task OI1 of tasks/ojs-import: `import_runs` (one per uploaded OJS export) and
`import_items` (one per OJS issue or article, linking it to the row it
became; deleting that row is refused).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c4f8a2d6e391"
down_revision: str | Sequence[str] | None = "b7e2c4a9d158"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _uuid(name: str, ref: str | None = None, ondelete: str = "CASCADE", **kw):
    fk = [sa.ForeignKey(ref, ondelete=ondelete)] if ref else []
    return sa.Column(name, postgresql.UUID(as_uuid=True), *fk, **kw)


def _jsonb(name: str) -> sa.Column:
    return sa.Column(
        name, postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
    )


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


def upgrade() -> None:
    op.create_table(
        "import_runs",
        _uuid("id", primary_key=True),
        _uuid("journal_id", "journals.id", nullable=False),
        sa.Column("status", sa.String(10), server_default="PARSING", nullable=False),
        sa.Column("file_key", sa.String(512), nullable=False),
        sa.Column("ojs_version", sa.String(20), nullable=True),
        _jsonb("report"),
        _jsonb("fills"),
        _uuid("created_by", "users.id", "SET NULL", nullable=True),
        _uuid("confirmed_by", "users.id", "SET NULL", nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('PARSING', 'READY', 'IMPORTING', 'CHECKING', 'DONE', 'FAILED')",
            name="ck_import_runs_status",
        ),
    )
    op.create_index(
        "ix_import_runs_journal", "import_runs", ["journal_id", "created_at"]
    )

    op.create_table(
        "import_items",
        _uuid("id", primary_key=True),
        _uuid("journal_id", "journals.id", nullable=False),
        _uuid("run_id", "import_runs.id", "SET NULL", nullable=True),
        sa.Column("ojs_type", sa.String(10), nullable=False),
        sa.Column("ojs_id", sa.String(64), nullable=False),
        _uuid("issue_id", "issues.id", "RESTRICT", nullable=True),
        _uuid("article_id", "articles.id", "RESTRICT", nullable=True),
        sa.Column("ojs_url", sa.Text(), nullable=True),
        sa.Column("imported_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("check_result", postgresql.JSONB(), nullable=True),
        _jsonb("fills"),
        *_timestamps(),
        sa.UniqueConstraint(
            "journal_id", "ojs_type", "ojs_id", name="uq_import_items_ojs_object"
        ),
        sa.CheckConstraint(
            "(ojs_type = 'ISSUE' AND issue_id IS NOT NULL AND article_id IS NULL)"
            " OR (ojs_type = 'ARTICLE' AND article_id IS NOT NULL"
            " AND issue_id IS NULL)",
            name="ck_import_items_target",
        ),
    )


def downgrade() -> None:
    op.drop_table("import_items")
    op.drop_index("ix_import_runs_journal", table_name="import_runs")
    op.drop_table("import_runs")
