"""pool free jobs

Revision ID: e3b9d5a2c817
Revises: c4f8e2a7d913
Create Date: 2026-12-14 12:00:00.000000

ARN's pool contract 0.2.0: a job carries the manuscript's language, and a
journal that charges no APC can post free jobs (no fee), which are accepted
by the reviewer instead of funded. Jobs posted before keep no language.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e3b9d5a2c817"
down_revision: str | Sequence[str] | None = "c4f8e2a7d913"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATUSES = "'OPEN', 'AWAITING_FUNDING', 'FUNDED', 'EXPIRED', 'CANCELLED', 'DONE'"
NEW_STATUSES = OLD_STATUSES + ", 'AWAITING_ACCEPTANCE', 'ACCEPTED'"


def upgrade() -> None:
    op.add_column("pool_jobs", sa.Column("language", sa.String(35), nullable=True))
    op.add_column(
        "pool_jobs",
        sa.Column("free", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "pool_jobs",
        sa.Column("acceptance_deadline", sa.DateTime(timezone=True), nullable=True),
    )
    op.alter_column("pool_jobs", "fee_cents", nullable=True)
    op.drop_constraint("ck_pool_jobs_fee", "pool_jobs", type_="check")
    op.create_check_constraint(
        "ck_pool_jobs_fee",
        "pool_jobs",
        "(free AND fee_cents IS NULL)"
        " OR (NOT free AND fee_cents IS NOT NULL AND fee_cents > 0)",
    )
    op.drop_constraint("ck_pool_jobs_status", "pool_jobs", type_="check")
    op.create_check_constraint(
        "ck_pool_jobs_status", "pool_jobs", f"status IN ({NEW_STATUSES})"
    )


def downgrade() -> None:
    free = op.get_bind().execute(sa.text("SELECT count(*) FROM pool_jobs WHERE free"))
    if free.scalar():
        raise RuntimeError(
            "Free pool jobs exist; the earlier schema can't hold them. "
            "Remove them first if you really mean to downgrade."
        )
    op.drop_constraint("ck_pool_jobs_status", "pool_jobs", type_="check")
    op.create_check_constraint(
        "ck_pool_jobs_status", "pool_jobs", f"status IN ({OLD_STATUSES})"
    )
    op.drop_constraint("ck_pool_jobs_fee", "pool_jobs", type_="check")
    op.create_check_constraint("ck_pool_jobs_fee", "pool_jobs", "fee_cents > 0")
    op.alter_column("pool_jobs", "fee_cents", nullable=False)
    op.drop_column("pool_jobs", "acceptance_deadline")
    op.drop_column("pool_jobs", "free")
    op.drop_column("pool_jobs", "language")
