"""ai_runs: personal-mode rows can be deleted

Revision ID: 5cbb3f1618a7
Revises: f7b2c9e4a1d3
Create Date: 2026-12-07 13:00:00.000000

Deleting an account (SPEC-identity R5) deletes its personal-mode AI runs
(audience OWNER): only the owner ever sees them, and their output is about
the owner's personal manuscripts. Every other row stays append-only, and
updates are unchanged: only the disposition can change.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "5cbb3f1618a7"
down_revision: str | Sequence[str] | None = "f7b2c9e4a1d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Kept in step with app/models/ai_run.py, which attaches the same function
# to create_all-built test databases.
GUARD_FUNCTION = """
CREATE OR REPLACE FUNCTION ai_runs_guard() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.audience = 'OWNER' THEN
            RETURN OLD;
        END IF;
        RAISE EXCEPTION 'ai_runs rows are never deleted, except personal (OWNER) rows; only the disposition can change';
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

# The function as d2f7a9c4b815 created it
PREVIOUS_FUNCTION = """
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


def upgrade() -> None:
    op.execute(GUARD_FUNCTION)


def downgrade() -> None:
    op.execute(PREVIOUS_FUNCTION)
