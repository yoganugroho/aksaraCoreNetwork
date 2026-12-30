"""publisher address

Revision ID: e9b4d2f7a618
Revises: d7a1f3c9b205
Create Date: 2026-12-30 12:00:00.000000

The publisher's office address, for the portal's footer. None until a super
admin fills it in: the footer stays as it was.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e9b4d2f7a618"
down_revision: str | Sequence[str] | None = "d7a1f3c9b205"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "publisher_profile", sa.Column("address", sa.String(500), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("publisher_profile", "address")
