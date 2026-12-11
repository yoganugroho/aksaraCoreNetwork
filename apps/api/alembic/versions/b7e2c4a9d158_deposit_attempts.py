"""deposit attempts

Revision ID: b7e2c4a9d158
Revises: a3d6f1c8b247
Create Date: 2026-11-18 23:00:00.000000

Task X11 of tasks/indexing: one row per try at sending an article to
Crossref (and DOAJ from X12), with its status, what was sent and what the
remote answered.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "b7e2c4a9d158"
down_revision: str | Sequence[str] | None = "a3d6f1c8b247"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "deposit_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "article_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("articles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("target", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), server_default="PENDING", nullable=False),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("doi", sa.String(255), nullable=True),
        sa.Column("remote_id", sa.String(255), nullable=True),
        sa.Column(
            "request_summary",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "messages",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("response_log", sa.Text(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        *[
            sa.Column(
                name,
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            )
            for name in ("created_at", "updated_at")
        ],
        sa.CheckConstraint(
            "target IN ('CROSSREF', 'DOAJ')", name="ck_deposit_attempts_target"
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'SUBMITTED', 'REGISTERED', 'FAILED')",
            name="ck_deposit_attempts_status",
        ),
    )
    op.create_index(
        "uq_deposit_attempts_event",
        "deposit_attempts",
        ["target", "event_id"],
        unique=True,
        postgresql_where=sa.text("event_id IS NOT NULL"),
    )
    op.create_index(
        "ix_deposit_attempts_article",
        "deposit_attempts",
        ["article_id", "target", "created_at"],
    )
    op.create_index(
        "ix_deposit_attempts_submitted",
        "deposit_attempts",
        ["submitted_at"],
        postgresql_where=sa.text("status = 'SUBMITTED'"),
    )


def downgrade() -> None:
    op.drop_table("deposit_attempts")
