"""
A journal's APC prices and how to pay them. Read and written by its journal
manager (or a super admin), shown on the public journal page. Show-only: no
payment is taken or tracked. Each save records which fields changed.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.apc.settings_events import APC_SETTINGS_CHANGED
from app.events import Actor, emit
from app.models.journal_apc_settings import DEFAULT_INTL_CURRENCY, JournalApcSettings
from app.models.user import User
from app.schemas.apc_settings import ApcSettingsIn, ApcSettingsView, PublicApc
from app.submissions.service import problem

_FIELDS = (
    "local_amount",
    "local_currency",
    "intl_amount",
    "intl_currency",
    "bank_accounts",
    "paypal",
    "note",
)


def view(row: JournalApcSettings | None) -> ApcSettingsView:
    if row is None:
        row = JournalApcSettings(intl_currency=DEFAULT_INTL_CURRENCY, bank_accounts=[])
    return ApcSettingsView(
        local_amount=row.local_amount,
        local_currency=row.local_currency,
        intl_amount=row.intl_amount,
        intl_currency=row.intl_currency,
        bank_accounts=row.bank_accounts,
        paypal=row.paypal,
        note=row.note,
    )


def public(row: JournalApcSettings | None) -> PublicApc | None:
    """None when there is nothing to show (the default currency alone isn't)."""
    if row is None:
        return None
    v = view(row)
    if (
        v.local_amount is None
        and v.intl_amount is None
        and not v.bank_accounts
        and not v.paypal
        and not v.note
    ):
        return None
    return PublicApc(**v.model_dump())


async def get(db: AsyncSession, journal_id: uuid.UUID) -> JournalApcSettings | None:
    return await db.get(JournalApcSettings, journal_id)


async def save(
    db: AsyncSession, journal_id: uuid.UUID, user: User, body: ApcSettingsIn
) -> JournalApcSettings:
    row = await db.get(JournalApcSettings, journal_id, with_for_update=True)
    sent = body.model_fields_set
    changes = {}
    for k in _FIELDS:
        if k not in sent:
            continue
        value = getattr(body, k)
        if k == "bank_accounts":
            value = [a.model_dump() for a in value or []]
        elif k == "intl_currency" and value is None:
            value = DEFAULT_INTL_CURRENCY
        changes[k] = value

    def after(k: str):
        return changes[k] if k in changes else getattr(row, k, None)

    if after("local_amount") is not None and after("local_currency") is None:
        raise problem(
            422,
            "validation",
            "Invalid APC settings",
            "A local price needs its currency",
            {"local_currency": "Choose the currency of the local price"},
        )
    if row is None:
        row = JournalApcSettings(
            journal_id=journal_id, intl_currency=DEFAULT_INTL_CURRENCY, bank_accounts=[]
        )
        db.add(row)
    for k, value in changes.items():
        setattr(row, k, value)
    if sent:
        emit(
            db,
            APC_SETTINGS_CHANGED,
            actor=Actor.user(user.id),
            journal_id=journal_id,
            payload={"fields": sorted(sent)},
        )
    await db.commit()
    await db.refresh(row)
    return row
