"""publisher WhatsApp number

Revision ID: f2c7a9e4b136
Revises: e9b4d2f7a618
Create Date: 2026-12-30 13:00:00.000000

The WhatsApp button in the portal's footer: digits with the country code, as
wa.me takes them. None until a super admin fills it in: no button.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f2c7a9e4b136"
down_revision: str | Sequence[str] | None = "e9b4d2f7a618"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "publisher_profile", sa.Column("whatsapp", sa.String(20), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("publisher_profile", "whatsapp")
