"""submission check reviews

Revision ID: c4e7a2d9f163
Revises: b7e2d9c4a618
Create Date: 2026-11-16 20:45:00.000000

SPEC-editorial-workflow AI section, task W5: the handling editor's keep or
discard for each flag of a submission-check run.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c4e7a2d9f163"
down_revision: str | Sequence[str] | None = "b7e2d9c4a618"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "submission_check_reviews",
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ai_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("choices", postgresql.JSONB(), nullable=False),
        sa.Column(
            "reviewed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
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


def downgrade() -> None:
    op.drop_table("submission_check_reviews")
