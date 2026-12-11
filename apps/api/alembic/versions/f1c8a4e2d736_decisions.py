"""decisions

Revision ID: f1c8a4e2d736
Revises: e3f9b1c7d204
Create Date: 2026-11-17 12:00:00.000000

SPEC-decisions, task D1: decisions and recommendations. One draft decision
per manuscript (partial unique index), and a sent row is never changed (a
trigger refuses UPDATE when the old status is SENT; DELETE stays allowed so a
manuscript's rows still cascade).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f1c8a4e2d736"
down_revision: str | Sequence[str] | None = "e3f9b1c7d204"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)

# Kept in step with app/models/decision.py, which attaches the same function
# and trigger to create_all-built test databases.
SENT_IS_FINAL_FUNCTION = """
CREATE OR REPLACE FUNCTION decisions_sent_is_final() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'decisions: a sent decision is never changed';
END;
$$ LANGUAGE plpgsql
"""
SENT_IS_FINAL_TRIGGER = (
    "CREATE TRIGGER decisions_sent_is_final BEFORE UPDATE ON decisions"
    " FOR EACH ROW WHEN (OLD.status = 'SENT')"
    " EXECUTE FUNCTION decisions_sent_is_final()"
)


def _user(name: str) -> sa.Column:
    return sa.Column(
        name, UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


def upgrade() -> None:
    op.create_table(
        "decisions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "manuscript_id",
            UUID,
            sa.ForeignKey("manuscripts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "version_id",
            UUID,
            sa.ForeignKey("manuscript_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "round_id",
            UUID,
            sa.ForeignKey("review_rounds.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("status", sa.String(10), server_default="DRAFT", nullable=False),
        sa.Column("letter_text", sa.Text(), nullable=True),
        sa.Column(
            "included_review_ids",
            postgresql.JSONB(),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("revision_due_on", sa.Date(), nullable=True),
        sa.Column(
            "attachment_ids",
            postgresql.JSONB(),
            server_default="[]",
            nullable=False,
        ),
        _user("created_by"),
        _user("sent_by"),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "ai_run_id",
            UUID,
            sa.ForeignKey("ai_runs.id", ondelete="SET NULL"),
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
        sa.CheckConstraint(
            "kind IN ('DECISION', 'RECOMMENDATION')", name="ck_decisions_kind"
        ),
        sa.CheckConstraint(
            "type IN ('ACCEPT', 'MINOR_REVISION', 'MAJOR_REVISION', 'REJECT')",
            name="ck_decisions_type",
        ),
        sa.CheckConstraint("status IN ('DRAFT', 'SENT')", name="ck_decisions_status"),
        sa.CheckConstraint(
            "status = 'DRAFT' OR (sent_at IS NOT NULL AND sent_by IS NOT NULL)",
            name="ck_decisions_sent_has_sender",
        ),
        sa.CheckConstraint(
            "revision_due_on IS NULL OR type IN ('MINOR_REVISION', 'MAJOR_REVISION')",
            name="ck_decisions_due_only_for_revisions",
        ),
    )
    op.create_index("ix_decisions_manuscript_id", "decisions", ["manuscript_id"])
    op.create_index(
        "uq_decisions_one_draft",
        "decisions",
        ["manuscript_id"],
        unique=True,
        postgresql_where=sa.text("status = 'DRAFT' AND kind = 'DECISION'"),
    )
    op.execute(SENT_IS_FINAL_FUNCTION)
    op.execute(SENT_IS_FINAL_TRIGGER)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS decisions_sent_is_final ON decisions")
    op.drop_table("decisions")
    op.execute("DROP FUNCTION IF EXISTS decisions_sent_is_final()")
