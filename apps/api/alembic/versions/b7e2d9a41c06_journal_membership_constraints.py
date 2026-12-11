"""journal membership constraints

Revision ID: b7e2d9a41c06
Revises: a3c9e1b7d4f2
Create Date: 2026-10-17 15:00:00.000000

Makes journal_memberships safe to rely on for per-journal permissions
(SPEC-journal-access R1):

- journal_id becomes a real FK to journals (ON DELETE CASCADE)
- CHECK: journal_id is NULL exactly when role = SUPER_ADMIN
- partial unique indexes: one row per (user, journal, role), and one
  platform row per user
- added_by_id: who granted the role (ON DELETE SET NULL)

Rows that would violate these are deleted first, and the counts printed.
In Phase 0 nothing but the grant-admin CLI wrote memberships, so the only
expected victims are placeholder rows pointing at journals that never
existed.

Downgrade drops the constraints and the column. Deleted rows are NOT
restored.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b7e2d9a41c06"
down_revision: Union[str, Sequence[str], None] = "a3c9e1b7d4f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


CLEANUP = [
    (
        "orphan",
        """
        DELETE FROM journal_memberships m
        WHERE m.journal_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM journals j WHERE j.id = m.journal_id)
        """,
    ),
    (
        "invalid",
        """
        DELETE FROM journal_memberships
        WHERE (journal_id IS NULL) <> (role = 'SUPER_ADMIN')
        """,
    ),
    (
        # Keep the oldest of each (user, journal, role); PARTITION BY treats
        # NULL journal_ids as equal, which covers platform rows too.
        "duplicate",
        """
        DELETE FROM journal_memberships
        WHERE id IN (
            SELECT id FROM (
                SELECT id, row_number() OVER (
                    PARTITION BY user_id, journal_id, role
                    ORDER BY created_at, id
                ) AS rn
                FROM journal_memberships
            ) ranked
            WHERE rn > 1
        )
        """,
    ),
]


def _cleanup() -> None:
    if context.is_offline_mode():
        for _, sql in CLEANUP:
            op.execute(sql)
        return
    bind = op.get_bind()
    for label, sql in CLEANUP:
        deleted = bind.execute(sa.text(sql)).rowcount
        print(f"journal_memberships: deleted {deleted} {label} row(s)")


def upgrade() -> None:
    _cleanup()

    op.add_column(
        "journal_memberships",
        sa.Column("added_by_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_journal_memberships_journal_id",
        "journal_memberships",
        "journals",
        ["journal_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_journal_memberships_added_by_id",
        "journal_memberships",
        "users",
        ["added_by_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_journal_memberships_platform_role",
        "journal_memberships",
        "(journal_id IS NULL) = (role = 'SUPER_ADMIN')",
    )
    op.create_index(
        "uq_journal_memberships_journal_role",
        "journal_memberships",
        ["user_id", "journal_id", "role"],
        unique=True,
        postgresql_where=sa.text("journal_id IS NOT NULL"),
    )
    op.create_index(
        "uq_journal_memberships_platform_role",
        "journal_memberships",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("journal_id IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_journal_memberships_platform_role", table_name="journal_memberships")
    op.drop_index("uq_journal_memberships_journal_role", table_name="journal_memberships")
    op.drop_constraint(
        "ck_journal_memberships_platform_role", "journal_memberships", type_="check"
    )
    op.drop_constraint(
        "fk_journal_memberships_added_by_id", "journal_memberships", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_journal_memberships_journal_id", "journal_memberships", type_="foreignkey"
    )
    op.drop_column("journal_memberships", "added_by_id")
