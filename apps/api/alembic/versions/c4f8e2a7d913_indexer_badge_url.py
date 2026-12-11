"""indexer badge url

Revision ID: c4f8e2a7d913
Revises: b7e3a1c94d52
Create Date: 2026-12-10 12:00:00.000000

A live badge image for an "Indexed in" entry (SCImago SJR widget, openJR
badge...), hotlinked from an allowlisted provider host. Only the image URL
is stored, never the provider's embed HTML.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c4f8e2a7d913"
down_revision: str | Sequence[str] | None = "b7e3a1c94d52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "journal_indexers", sa.Column("badge_url", sa.String(500), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("journal_indexers", "badge_url")
