"""submissions withdrawal

Revision ID: a6c3e9d2f417
Revises: e1b5f8a3c672
Create Date: 2026-11-16 19:30:00.000000

SPEC-submissions R8, task S7: when a manuscript was withdrawn and the
submitter's reason. Events carry ids only, so the reason lives here.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a6c3e9d2f417"
down_revision: str | Sequence[str] | None = "e1b5f8a3c672"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "manuscripts",
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "manuscripts", sa.Column("withdrawal_reason", sa.Text(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("manuscripts", "withdrawal_reason")
    op.drop_column("manuscripts", "withdrawn_at")
