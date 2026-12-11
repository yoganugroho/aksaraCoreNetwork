"""journal indexing settings

Revision ID: a3d6f1c8b247
Revises: f2b7d4e9a316
Create Date: 2026-11-18 22:00:00.000000

Task X9 of tasks/indexing: a journal's DOI prefix and suffix pattern, its
Crossref depositor and credentials, its DOAJ key, and the auto-deposit
toggles. Secrets are stored encrypted (app/core/secrets.py).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a3d6f1c8b247"
down_revision: str | Sequence[str] | None = "f2b7d4e9a316"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "journal_indexing_settings",
        sa.Column(
            "journal_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("journals.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("doi_prefix", sa.String(20), nullable=True),
        sa.Column(
            "doi_suffix_pattern",
            sa.String(100),
            server_default="{short_name}.{n}",
            nullable=False,
        ),
        sa.Column("doi_counter", sa.Integer(), server_default="0", nullable=False),
        sa.Column("crossref_depositor_name", sa.String(255), nullable=True),
        sa.Column("crossref_depositor_email", sa.String(255), nullable=True),
        sa.Column("crossref_username", sa.String(255), nullable=True),
        sa.Column("crossref_password_encrypted", sa.Text(), nullable=True),
        sa.Column("doaj_api_key_encrypted", sa.Text(), nullable=True),
        sa.Column(
            "crossref_auto_deposit",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column(
            "doaj_auto_deposit", sa.Boolean(), server_default="false", nullable=False
        ),
        *[
            sa.Column(
                name,
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            )
            for name in ("created_at", "updated_at")
        ],
        sa.CheckConstraint(
            r"doi_prefix IS NULL OR doi_prefix ~ '^10\.[0-9]{4,9}$'",
            name="ck_journal_indexing_settings_doi_prefix",
        ),
        sa.CheckConstraint(
            "doi_counter >= 0", name="ck_journal_indexing_settings_counter"
        ),
    )


def downgrade() -> None:
    op.drop_table("journal_indexing_settings")
