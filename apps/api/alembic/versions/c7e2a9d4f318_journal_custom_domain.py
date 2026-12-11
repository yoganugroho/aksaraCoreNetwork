"""journal custom domain

Revision ID: c7e2a9d4f318
Revises: b3d8f1e2a610
Create Date: 2026-11-16 15:00:00.000000

SPEC-journal-setup R10: a journal's public page can also be served on its own
host. Unique, so one host never resolves to two journals.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c7e2a9d4f318"
down_revision: str | Sequence[str] | None = "b3d8f1e2a610"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("journals", sa.Column("custom_domain", sa.String(253), nullable=True))
    op.create_unique_constraint(
        "uq_journals_custom_domain", "journals", ["custom_domain"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_journals_custom_domain", "journals", type_="unique")
    op.drop_column("journals", "custom_domain")
