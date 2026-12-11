"""journal indexers

Revision ID: f2c7a9d4e381
Revises: e4a9c2d7b615
Create Date: 2026-11-18 20:00:00.000000

"Indexed in" badges of a journal's public site: the services that index the
journal (DOAJ, Scopus, SINTA...), each linking to the journal's profile there
with an uploaded logo (journal_assets kind INDEXER_LOGO; the kind column is a
non-native enum of length 20, so it needs no change).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f2c7a9d4e381"
down_revision: str | Sequence[str] | None = "e4a9c2d7b615"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "journal_indexers",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "journal_id",
            UUID,
            sa.ForeignKey("journals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("url", sa.String(500), nullable=False),
        sa.Column(
            "logo_asset_id",
            UUID,
            sa.ForeignKey("journal_assets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_journal_indexers_journal_id", "journal_indexers", ["journal_id"]
    )


def downgrade() -> None:
    # Indexer logos would be orphaned assets of an unknown kind once the
    # code that knows INDEXER_LOGO is gone.
    op.execute("DELETE FROM journal_assets WHERE kind = 'INDEXER_LOGO'")
    op.drop_table("journal_indexers")
