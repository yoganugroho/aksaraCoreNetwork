"""queued tasks

Revision ID: b4c8f1e6a937
Revises: a7d3e9c2b514
Create Date: 2026-12-25 12:00:00.000000

Work for the background worker, saved in the same transaction as the change
that asks for it. A row is deleted once its task has been sent, so the table
is normally empty.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "b4c8f1e6a937"
down_revision: str | Sequence[str] | None = "a7d3e9c2b514"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "queued_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("task", sa.String(200), nullable=False),
        sa.Column("args", sa.Text(), nullable=False),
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
    op.drop_table("queued_tasks")
