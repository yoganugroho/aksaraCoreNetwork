"""decision letter draft

Revision ID: a7d3e9c1b452
Revises: f1c8a4e2d736
Create Date: 2026-11-17 18:00:00.000000

SPEC-decisions AI section, task D6: the ledger lists the review ids a run
read (`ai_runs.input_review_ids`; the inputs themselves are still not
stored), and a draft keeps the AI's letter as filled in, so the disposition
can be told at send (`decisions.ai_letter_text`).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a7d3e9c1b452"
down_revision: str | Sequence[str] | None = "f1c8a4e2d736"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ai_runs",
        sa.Column("input_review_ids", postgresql.JSONB(), nullable=True),
    )
    op.add_column("decisions", sa.Column("ai_letter_text", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("decisions", "ai_letter_text")
    op.drop_column("ai_runs", "input_review_ids")
