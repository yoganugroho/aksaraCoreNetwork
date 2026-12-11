"""identity part 2: unique ORCID iD, existing accounts verified

Revision ID: a6c3e9d27b14
Revises: d2f7a9c4b815
Create Date: 2026-11-12 12:00:00.000000

SPEC-identity R4: an ORCID iD belongs to one account (unique index; NULLs
allowed). R3, decision 1 (2026-11-12): accounts that exist when email
verification ships count as verified. The downgrade drops the index but
leaves is_verified alone: who was verified before can't be known.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import context, op

# revision identifiers, used by Alembic.
revision: str = "a6c3e9d27b14"
down_revision: str | Sequence[str] | None = "d2f7a9c4b815"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if not context.is_offline_mode():
        shared = (
            op.get_bind()
            .execute(
                sa.text(
                    "SELECT count(*) FROM (SELECT orcid_id FROM users"
                    " WHERE orcid_id IS NOT NULL GROUP BY orcid_id"
                    " HAVING count(*) > 1) d"
                )
            )
            .scalar_one()
        )
        if shared:
            raise RuntimeError(
                f"{shared} ORCID iD(s) are held by more than one account: accounts"
                " that share an ORCID iD must be fixed by hand before this migration"
            )
    op.create_index("ix_users_orcid_id", "users", ["orcid_id"], unique=True)

    if context.is_offline_mode():
        op.execute("UPDATE users SET is_verified = true WHERE NOT is_verified")
        return
    bind = op.get_bind()
    total = bind.execute(sa.text("SELECT count(*) FROM users")).scalar_one()
    marked = bind.execute(
        sa.text("UPDATE users SET is_verified = true WHERE NOT is_verified")
    ).rowcount
    print(f"identity: {marked} of {total} existing accounts marked verified")


def downgrade() -> None:
    op.drop_index("ix_users_orcid_id", table_name="users")
