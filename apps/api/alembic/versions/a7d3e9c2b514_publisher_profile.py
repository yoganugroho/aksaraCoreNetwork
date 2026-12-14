"""publisher profile

Revision ID: a7d3e9c2b514
Revises: e3b9d5a2c817
Create Date: 2026-12-14 15:00:00.000000

The publisher behind this install: what its public portal shows and whether
`/` serves the portal or the Aksara page. One row at most; none until a
super admin saves, and no row means the Aksara page, as before.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a7d3e9c2b514"
down_revision: str | Sequence[str] | None = "e3b9d5a2c817"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "publisher_profile",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(255), nullable=True),
        sa.Column("about", sa.Text(), nullable=True),
        sa.Column("contact_email", sa.String(255), nullable=True),
        sa.Column("website_url", sa.String(500), nullable=True),
        sa.Column("accent", sa.String(7), nullable=True),
        sa.Column(
            "home_page", sa.String(10), nullable=False, server_default="MARKETING"
        ),
        sa.Column("logo_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("logo_media_type", sa.String(50), nullable=True),
        sa.Column("logo_width", sa.Integer(), nullable=True),
        sa.Column("logo_height", sa.Integer(), nullable=True),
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
        sa.CheckConstraint("id = 1", name="ck_publisher_profile_one_row"),
        sa.CheckConstraint(
            "home_page IN ('MARKETING', 'PORTAL')",
            name="ck_publisher_profile_home_page",
        ),
    )


def downgrade() -> None:
    op.drop_table("publisher_profile")
