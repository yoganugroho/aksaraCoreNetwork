"""publisher cover photo

Revision ID: c6e2a8d4f051
Revises: b4c8f1e6a937
Create Date: 2026-12-28 15:00:00.000000

The photo behind the publisher's name on its portal. None until a super
admin uploads one: the portal keeps its plain band, as before.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c6e2a8d4f051"
down_revision: str | Sequence[str] | None = "b4c8f1e6a937"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "publisher_profile",
        sa.Column("cover_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "publisher_profile", sa.Column("cover_media_type", sa.String(50), nullable=True)
    )
    op.add_column(
        "publisher_profile", sa.Column("cover_width", sa.Integer(), nullable=True)
    )
    op.add_column(
        "publisher_profile", sa.Column("cover_height", sa.Integer(), nullable=True)
    )


def downgrade() -> None:
    for column in ("cover_height", "cover_width", "cover_media_type", "cover_id"):
        op.drop_column("publisher_profile", column)
