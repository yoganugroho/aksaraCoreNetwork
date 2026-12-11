"""users.tokens_valid_after

Revision ID: e8a3d1c7f025
Revises: c4f1a8e2b9d3
Create Date: 2026-11-09 23:30:00.000000

SPEC-identity R1: tokens whose iat is earlier than users.tokens_valid_after
are rejected. Password reset sets it, which signs the user out everywhere.
Nullable, no backfill: NULL means no cutoff.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e8a3d1c7f025"
down_revision: Union[str, Sequence[str], None] = "c4f1a8e2b9d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("tokens_valid_after", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "tokens_valid_after")
