"""add manuscripts.keywords and manuscripts.authors

Revision ID: a3c9e1b7d4f2
Revises: f8b2c1a4d923
Create Date: 2026-10-17 12:00:00.000000

The Manuscript model gained keywords/authors (JSONB) for AI metadata
extraction without a migration, so every SELECT on manuscripts failed
with UndefinedColumn on Alembic-built databases. IF NOT EXISTS keeps
this safe on databases that were created with metadata.create_all().
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a3c9e1b7d4f2"
down_revision: Union[str, Sequence[str], None] = "f8b2c1a4d923"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE manuscripts ADD COLUMN IF NOT EXISTS keywords JSONB")
    op.execute("ALTER TABLE manuscripts ADD COLUMN IF NOT EXISTS authors JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE manuscripts DROP COLUMN IF EXISTS authors")
    op.execute("ALTER TABLE manuscripts DROP COLUMN IF EXISTS keywords")
