"""journal apc settings

Revision ID: b7e3a1c94d52
Revises: 5cbb3f1618a7
Create Date: 2026-12-10 10:00:00.000000

A journal's APC prices and how to pay them (local and international
price, up to two bank accounts with SWIFT/BIC, PayPal, a note). Shown on
the public journal page only; no payment is taken or tracked.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "b7e3a1c94d52"
down_revision: str | Sequence[str] | None = "5cbb3f1618a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "journal_apc_settings",
        sa.Column(
            "journal_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("journals.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("local_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("local_currency", sa.String(3), nullable=True),
        sa.Column("intl_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("intl_currency", sa.String(3), server_default="USD", nullable=False),
        sa.Column(
            "bank_accounts",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("paypal", sa.String(255), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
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
            "local_amount IS NULL OR local_amount >= 0",
            name="ck_journal_apc_settings_local_amount",
        ),
        sa.CheckConstraint(
            "intl_amount IS NULL OR intl_amount >= 0",
            name="ck_journal_apc_settings_intl_amount",
        ),
        sa.CheckConstraint(
            "local_currency IS NULL OR local_currency ~ '^[A-Z]{3}$'",
            name="ck_journal_apc_settings_local_currency",
        ),
        sa.CheckConstraint(
            "intl_currency ~ '^[A-Z]{3}$'",
            name="ck_journal_apc_settings_intl_currency",
        ),
        sa.CheckConstraint(
            "jsonb_array_length(bank_accounts) <= 2",
            name="ck_journal_apc_settings_bank_accounts",
        ),
    )


def downgrade() -> None:
    op.drop_table("journal_apc_settings")
