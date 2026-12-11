"""editor assignments

Revision ID: f5b2c8d1e947
Revises: a6c3e9d2f417
Create Date: 2026-11-16 20:00:00.000000

SPEC-editorial-workflow R2, task W2: a manuscript's handling editors. One
active lead per manuscript, one active row per editor; removal keeps the row.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f5b2c8d1e947"
down_revision: str | Sequence[str] | None = "a6c3e9d2f417"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "editor_assignments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "manuscript_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("manuscripts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("is_lead", sa.Boolean(), nullable=False),
        sa.Column(
            "assigned_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_editor_assignments_user_id", "editor_assignments", ["user_id"])
    op.create_index(
        "uq_editor_assignments_active_lead",
        "editor_assignments",
        ["manuscript_id"],
        unique=True,
        postgresql_where=sa.text("is_lead AND removed_at IS NULL"),
    )
    op.create_index(
        "uq_editor_assignments_active_editor",
        "editor_assignments",
        ["manuscript_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("removed_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("editor_assignments")
