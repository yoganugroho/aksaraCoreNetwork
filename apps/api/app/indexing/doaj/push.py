"""
Running one DOAJ push attempt (task X12). DOAJ answers at once, so an
attempt goes PENDING → REGISTERED | FAILED with no polling.

The first push creates the DOAJ article and its id is kept as the attempt's
`remote_id`; later pushes update that record instead of creating a
duplicate. If DOAJ no longer has it (404), the push creates it again.
Network errors propagate for the task to retry; the row lock is held through
the call so a duplicate copy of the task waits and then sees it finished.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.secrets import decrypt_secret
from app.indexing.attempts import finish
from app.indexing.deposit_events import DOAJ
from app.indexing.doaj import client
from app.indexing.doaj.payload import build, preflight
from app.models.deposit_attempt import DepositAttempt
from app.models.journal import Journal
from app.models.journal_indexing_settings import JournalIndexingSettings
from app.models.publishing import Article
from app.publishing import public


async def _known_id(db: AsyncSession, article_id: uuid.UUID) -> str | None:
    """DOAJ's id for this article, from the last push that worked."""
    return await db.scalar(
        select(DepositAttempt.remote_id)
        .where(
            DepositAttempt.article_id == article_id,
            DepositAttempt.target == DOAJ,
            DepositAttempt.status == "REGISTERED",
            DepositAttempt.remote_id.isnot(None),
        )
        .order_by(DepositAttempt.created_at.desc())
        .limit(1)
    )


async def send(db: AsyncSession, attempt_id: uuid.UUID) -> None:
    attempt = await db.get(DepositAttempt, attempt_id, with_for_update=True)
    if attempt is None or attempt.status != "PENDING":
        return
    if not settings.feature_doi_registration:
        await finish(db, attempt, "FAILED", ["DOAJ pushes are turned off."])
        return
    article = await db.get(Article, attempt.article_id)
    if article.status != "PUBLISHED":
        await finish(
            db, attempt, "FAILED", ["Only a published article can be sent to DOAJ."]
        )
        return
    journal = await db.get(Journal, article.journal_id)
    row = await db.get(JournalIndexingSettings, article.journal_id)
    data = await public.article(db, journal.short_name, article.id)
    data["primary_language"] = journal.primary_language
    key_set = row is not None and row.doaj_api_key_encrypted is not None
    problems = preflight(data, key_set)
    if problems:
        await finish(db, attempt, "FAILED", problems)
        return

    payload = build(data)
    api_key = decrypt_secret(row.doaj_api_key_encrypted)
    known = await _known_id(db, article.id)
    attempt.doi = article.doi
    try:
        if known is None:
            remote_id, text = await client.create(payload, api_key)
            operation = "create"
        else:
            try:
                text = await client.update(known, payload, api_key)
                remote_id, operation = known, "update"
            except client.DoajNotFoundError:
                remote_id, text = await client.create(payload, api_key)
                operation = "create"
    except client.DoajRefusedError as refused:
        await finish(db, attempt, "FAILED", [refused.message], refused.text)
        return
    attempt.remote_id = remote_id
    attempt.request_summary = {
        "operation": operation,
        "doi": article.doi,
        "endpoint": settings.doaj_base_url,
    }
    await finish(db, attempt, "REGISTERED", [], text)


async def fail(db: AsyncSession, attempt_id: uuid.UUID, message: str) -> None:
    attempt = await db.get(DepositAttempt, attempt_id, with_for_update=True)
    if attempt is not None and attempt.status == "PENDING":
        await finish(db, attempt, "FAILED", [message])
