"""
JournalApcSettings: what a journal charges authors (APC) and how to pay it.
Show-only: the journal's public page lists the prices, up to two bank
accounts (with SWIFT/BIC for transfers from abroad), a PayPal email or link
and a note. No payment is taken, checked or tracked here.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

DEFAULT_INTL_CURRENCY = "USD"
MAX_BANK_ACCOUNTS = 2


class JournalApcSettings(Base):
    __tablename__ = "journal_apc_settings"
    __table_args__ = (
        CheckConstraint(
            "local_amount IS NULL OR local_amount >= 0",
            name="ck_journal_apc_settings_local_amount",
        ),
        CheckConstraint(
            "intl_amount IS NULL OR intl_amount >= 0",
            name="ck_journal_apc_settings_intl_amount",
        ),
        CheckConstraint(
            "local_currency IS NULL OR local_currency ~ '^[A-Z]{3}$'",
            name="ck_journal_apc_settings_local_currency",
        ),
        CheckConstraint(
            "intl_currency ~ '^[A-Z]{3}$'",
            name="ck_journal_apc_settings_intl_currency",
        ),
        CheckConstraint(
            f"jsonb_array_length(bank_accounts) <= {MAX_BANK_ACCOUNTS}",
            name="ck_journal_apc_settings_bank_accounts",
        ),
    )

    journal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="CASCADE"),
        primary_key=True,
    )
    local_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    local_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    intl_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    intl_currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default=DEFAULT_INTL_CURRENCY,
        server_default=DEFAULT_INTL_CURRENCY,
    )
    # [{label, bank_name, account_holder, account_number, currency, swift_bic}]
    bank_accounts: Mapped[list[dict]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    paypal: Mapped[str | None] = mapped_column(String(255), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
