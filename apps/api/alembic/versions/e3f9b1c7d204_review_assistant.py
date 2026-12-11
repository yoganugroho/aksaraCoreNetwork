"""review assistant

Revision ID: e3f9b1c7d204
Revises: c4e7a2d9f163
Create Date: 2026-11-17 09:00:00.000000

SPEC-peer-review AI section, task P7: a review-assistant job and its
comments belong to a reviewer's assignment, so they reach that reviewer
only and never the manuscript's owner.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e3f9b1c7d204"
down_revision: str | Sequence[str] | None = "c4e7a2d9f163"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("ai_jobs", "review_comments")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(
            table,
            sa.Column(
                "assignment_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey(
                    "review_assignments.id",
                    ondelete="CASCADE",
                    name=f"fk_{table}_assignment_id",
                ),
                nullable=True,
            ),
        )
        op.create_index(f"ix_{table}_assignment_id", table, ["assignment_id"])


def downgrade() -> None:
    for table in TABLES:
        op.drop_index(f"ix_{table}_assignment_id", table_name=table)
        op.drop_column(table, "assignment_id")
