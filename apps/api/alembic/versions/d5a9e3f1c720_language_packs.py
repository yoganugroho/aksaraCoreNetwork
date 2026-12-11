"""language packs

Revision ID: d5a9e3f1c720
Revises: c4f8a2d6e391
Create Date: 2026-11-19 16:00:00.000000

tasks/web-i18n L3 and L4: installed interface languages for the web app, and
each person's chosen interface language.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "d5a9e3f1c720"
down_revision: str | Sequence[str] | None = "c4f8a2d6e391"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "language_packs",
        sa.Column("locale", sa.String(35), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("version", sa.String(20), nullable=False),
        sa.Column("messages", postgresql.JSONB(), nullable=False),
        sa.Column("translated", sa.Integer(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column(
            "installed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("installed_at", sa.DateTime(timezone=True), nullable=False),
        *[
            sa.Column(
                name,
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            )
            for name in ("created_at", "updated_at")
        ],
    )
    op.add_column("users", sa.Column("ui_language", sa.String(35), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "ui_language")
    op.drop_table("language_packs")
