"""
A journal's indexing settings (tasks/indexing X9). Read and written by its
journal manager (or a super admin). Secrets are encrypted at rest and never
returned or logged; each save records which fields changed, never values.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.secrets import encrypt_secret
from app.events import Actor, emit
from app.indexing.settings_events import SETTINGS_CHANGED
from app.models.journal_indexing_settings import (
    DEFAULT_SUFFIX_PATTERN,
    JournalIndexingSettings,
)
from app.models.user import User
from app.schemas.indexing_settings import IndexingSettingsIn, IndexingSettingsView

_PLAIN = (
    "doi_prefix",
    "doi_suffix_pattern",
    "crossref_depositor_name",
    "crossref_depositor_email",
    "crossref_username",
    "crossref_auto_deposit",
    "doaj_auto_deposit",
)
_SECRETS = {
    "crossref_password": "crossref_password_encrypted",
    "doaj_api_key": "doaj_api_key_encrypted",
}
# Columns that can't be NULL get their default back when cleared
_DEFAULTS = {
    "doi_suffix_pattern": DEFAULT_SUFFIX_PATTERN,
    "crossref_auto_deposit": False,
    "doaj_auto_deposit": False,
}


def view(row: JournalIndexingSettings | None) -> IndexingSettingsView:
    if row is None:
        row = JournalIndexingSettings(
            doi_suffix_pattern=DEFAULT_SUFFIX_PATTERN,
            crossref_auto_deposit=False,
            doaj_auto_deposit=False,
        )
    return IndexingSettingsView(
        **{k: getattr(row, k) for k in _PLAIN},
        crossref_password_set=row.crossref_password_encrypted is not None,
        doaj_api_key_set=row.doaj_api_key_encrypted is not None,
    )


async def get(
    db: AsyncSession, journal_id: uuid.UUID
) -> JournalIndexingSettings | None:
    return await db.get(JournalIndexingSettings, journal_id)


async def save(
    db: AsyncSession, journal_id: uuid.UUID, user: User, body: IndexingSettingsIn
) -> JournalIndexingSettings:
    row = await db.get(JournalIndexingSettings, journal_id, with_for_update=True)
    if row is None:
        row = JournalIndexingSettings(journal_id=journal_id)
        db.add(row)
    sent = body.model_fields_set
    for k in _PLAIN:
        if k in sent:
            value = getattr(body, k)
            setattr(
                row, k, _DEFAULTS.get(k) if value is None and k in _DEFAULTS else value
            )
    for k, column in _SECRETS.items():
        if k in sent:
            value = getattr(body, k)
            setattr(row, column, encrypt_secret(value) if value is not None else None)
    if sent:
        emit(
            db,
            SETTINGS_CHANGED,
            actor=Actor.user(user.id),
            journal_id=journal_id,
            payload={"fields": sorted(sent)},
        )
    await db.commit()
    await db.refresh(row)
    return row
