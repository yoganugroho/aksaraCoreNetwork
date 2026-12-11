"""machine-translated texts

Revision ID: f2b7d4e9a316
Revises: f2c7a9d4e381
Create Date: 2026-11-18 21:00:00.000000

Task PB8 (submissions M2 delta 1; m2-domain-model decision 9): a text in a
draft may be machine-translated, with its run, until the author approves it.
The same four columns article_texts has (PB1).

Placed after f2c7a9d4e381 (journal indexers, another session's work on the same
parent), so there is one head.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f2b7d4e9a316"
down_revision: str | Sequence[str] | None = "f2c7a9d4e381"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.add_column(
        "manuscript_texts",
        sa.Column(
            "machine_translated", sa.Boolean(), server_default="false", nullable=False
        ),
    )
    op.add_column(
        "manuscript_texts",
        sa.Column(
            "ai_run_id",
            UUID,
            sa.ForeignKey("ai_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "manuscript_texts",
        sa.Column(
            "approved_by",
            UUID,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "manuscript_texts",
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_manuscript_texts_translation",
        "manuscript_texts",
        "machine_translated OR (approved_at IS NULL AND ai_run_id IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_manuscript_texts_translation", "manuscript_texts", type_="check"
    )
    for column in ("approved_at", "approved_by", "ai_run_id", "machine_translated"):
        op.drop_column("manuscript_texts", column)
