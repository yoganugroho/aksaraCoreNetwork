"""ai_runs ledger, journal provider keys, sections per file, comments per run

Revision ID: d2f7a9c4b815
Revises: c9d4e2f81a37
Create Date: 2026-11-12 14:00:00.000000

SPEC-ai-gateway R3, R4 (task G1):

- ai_runs: one row per AI call attempt. It holds ids, not foreign keys
  (domain-model decision 5), so deleting a manuscript, job or journal never
  touches the ledger. A trigger refuses deletes and any update except the
  human disposition (disposition, disposition_by, disposition_at, updated_at).
- ai_provider_configs: journal_id and is_default; owner_id becomes nullable
  and exactly one of the two is set. At most one default per journal.
- manuscript_sections.file_id: the file a section was extracted from.
  Backfilled to each manuscript's version-1 SUBMISSION file from files F1.
- review_comments.ai_run_id: the run that produced a comment. Old comments
  keep NULL; no ledger rows are invented for them (domain-model decision 5).

Downgrade drops all of it. Journal provider configs have no owner, so they
can't be kept once owner_id is required again: they are deleted.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d2f7a9c4b815"
down_revision: Union[str, Sequence[str], None] = "c9d4e2f81a37"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CHECKS = {
    "ck_ai_runs_audience": "audience IN ('STAFF', 'AUTHOR', 'REVIEWER', 'OWNER')",
    "ck_ai_runs_requester_type": "requester_type IN ('USER', 'SYSTEM', 'AGENT')",
    "ck_ai_runs_status": "status IN ('SUCCEEDED', 'FAILED', 'REFUSED')",
    "ck_ai_runs_key_source": "key_source IS NULL OR key_source IN ('JOURNAL', 'USER')",
    "ck_ai_runs_disposition": (
        "disposition IN ('PENDING', 'KEPT', 'EDITED', 'DISCARDED')"
    ),
}

# Kept in step with app/models/ai_run.py, which attaches the same function
# and trigger to create_all-built test databases.
GUARD_FUNCTION = """
CREATE OR REPLACE FUNCTION ai_runs_guard() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'ai_runs rows are never deleted; only the disposition can change';
    END IF;
    IF (to_jsonb(NEW) - ARRAY['disposition', 'disposition_by', 'disposition_at', 'updated_at'])
       IS DISTINCT FROM
       (to_jsonb(OLD) - ARRAY['disposition', 'disposition_by', 'disposition_at', 'updated_at'])
    THEN
        RAISE EXCEPTION 'ai_runs: only the disposition can change';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""
GUARD_TRIGGER = (
    "CREATE TRIGGER ai_runs_guard BEFORE UPDATE OR DELETE ON ai_runs"
    " FOR EACH ROW EXECUTE FUNCTION ai_runs_guard()"
)


def _uuid() -> postgresql.UUID:
    return postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "ai_runs",
        sa.Column("id", _uuid(), primary_key=True),
        # What and for whom
        sa.Column("assistant", sa.String(50), nullable=False),
        sa.Column("journal_id", _uuid(), nullable=True),
        sa.Column("manuscript_id", _uuid(), nullable=True),
        sa.Column("version_id", _uuid(), nullable=True),
        sa.Column("input_file_id", _uuid(), nullable=True),
        sa.Column("audience", sa.String(10), nullable=False),
        sa.Column("requester_type", sa.String(10), nullable=False),
        sa.Column("requester_id", _uuid(), nullable=True),
        sa.Column("job_id", _uuid(), nullable=True),
        # How
        sa.Column("provider", sa.String(50), nullable=True),
        sa.Column("model", sa.String(100), nullable=True),
        sa.Column("key_source", sa.String(10), nullable=True),
        sa.Column("prompt_template_id", sa.String(100), nullable=True),
        sa.Column("prompt_template_version", sa.Integer(), nullable=True),
        sa.Column("input_hash", sa.String(64), nullable=True),
        # Result
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("reason", sa.String(100), nullable=True),
        sa.Column("tokens_in", sa.Integer(), nullable=True),
        sa.Column("tokens_out", sa.Integer(), nullable=True),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("output", sa.Text(), nullable=True),
        # Human disposition: the only part of a row that changes
        sa.Column(
            "disposition", sa.String(10), nullable=False, server_default="PENDING"
        ),
        sa.Column("disposition_by", _uuid(), nullable=True),
        sa.Column("disposition_at", sa.DateTime(timezone=True), nullable=True),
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
        *(sa.CheckConstraint(cond, name=name) for name, cond in CHECKS.items()),
    )
    for column in ("journal_id", "manuscript_id", "requester_id", "job_id"):
        op.create_index(f"ix_ai_runs_{column}", "ai_runs", [column])
    op.create_index("ix_ai_runs_created_at", "ai_runs", ["created_at"])
    op.execute(GUARD_FUNCTION)
    op.execute(GUARD_TRIGGER)

    # Journal provider keys
    op.add_column(
        "ai_provider_configs",
        sa.Column(
            "journal_id",
            _uuid(),
            sa.ForeignKey(
                "journals.id",
                ondelete="CASCADE",
                name="fk_ai_provider_configs_journal_id",
            ),
            nullable=True,
        ),
    )
    op.add_column(
        "ai_provider_configs",
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.alter_column("ai_provider_configs", "owner_id", nullable=True)
    op.create_check_constraint(
        "ck_ai_provider_configs_owner_or_journal",
        "ai_provider_configs",
        "(owner_id IS NULL) <> (journal_id IS NULL)",
    )
    op.create_index(
        "ix_ai_provider_configs_journal_id", "ai_provider_configs", ["journal_id"]
    )
    op.create_index(
        "uq_ai_provider_configs_journal_default",
        "ai_provider_configs",
        ["journal_id"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )

    # Sections belong to a file; comments to the run that made them
    op.add_column(
        "manuscript_sections",
        sa.Column(
            "file_id",
            _uuid(),
            sa.ForeignKey(
                "files.id", ondelete="CASCADE", name="fk_manuscript_sections_file_id"
            ),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_manuscript_sections_file_id", "manuscript_sections", ["file_id"]
    )
    op.add_column(
        "review_comments",
        sa.Column(
            "ai_run_id",
            _uuid(),
            sa.ForeignKey("ai_runs.id", name="fk_review_comments_ai_run_id"),
            nullable=True,
        ),
    )
    op.create_index("ix_review_comments_ai_run_id", "review_comments", ["ai_run_id"])

    op.execute(
        """
        UPDATE manuscript_sections s SET file_id = f.id
        FROM files f JOIN manuscript_versions v ON v.id = f.version_id
        WHERE f.manuscript_id = s.manuscript_id AND v.number = 1
          AND f.stage = 'SUBMISSION' AND f.component = 'MANUSCRIPT'
        """
    )
    if context.is_offline_mode():
        return
    bind = op.get_bind()
    total, linked = bind.execute(
        sa.text("SELECT count(*), count(file_id) FROM manuscript_sections")
    ).one()
    print(f"ai_runs: {linked} of {total} manuscript sections linked to their file")


def downgrade() -> None:
    op.drop_index("ix_review_comments_ai_run_id", table_name="review_comments")
    op.drop_constraint(
        "fk_review_comments_ai_run_id", "review_comments", type_="foreignkey"
    )
    op.drop_column("review_comments", "ai_run_id")
    op.drop_index("ix_manuscript_sections_file_id", table_name="manuscript_sections")
    op.drop_constraint(
        "fk_manuscript_sections_file_id", "manuscript_sections", type_="foreignkey"
    )
    op.drop_column("manuscript_sections", "file_id")

    op.execute("DELETE FROM ai_provider_configs WHERE owner_id IS NULL")
    op.drop_index(
        "uq_ai_provider_configs_journal_default", table_name="ai_provider_configs"
    )
    op.drop_index("ix_ai_provider_configs_journal_id", table_name="ai_provider_configs")
    op.drop_constraint(
        "ck_ai_provider_configs_owner_or_journal", "ai_provider_configs", type_="check"
    )
    op.alter_column("ai_provider_configs", "owner_id", nullable=False)
    op.drop_column("ai_provider_configs", "is_default")
    op.drop_constraint(
        "fk_ai_provider_configs_journal_id", "ai_provider_configs", type_="foreignkey"
    )
    op.drop_column("ai_provider_configs", "journal_id")

    op.execute("DROP TRIGGER IF EXISTS ai_runs_guard ON ai_runs")
    op.drop_table("ai_runs")
    op.execute("DROP FUNCTION IF EXISTS ai_runs_guard()")
