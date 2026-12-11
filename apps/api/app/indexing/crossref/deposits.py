"""
Running one Crossref deposit attempt (task X11). The Celery tasks in
`app/workers/indexing_tasks.py` only call these and decide on retries.

    send(attempt)  PENDING → SUBMITTED, or FAILED with pre-flight messages or
                   Crossref's refusal. Network errors propagate (retried).
    check(attempt) SUBMITTED → REGISTERED | FAILED once Crossref's log says
                   so; "poll" while it hasn't processed the file yet.

`send` keeps the attempt's row lock (and the journal's DOI counter lock)
through the HTTP call, so a duplicate copy of the task waits and then sees
SUBMITTED; a network error rolls the DOI assignment back with it.

Credentials are decrypted here, passed straight to the client and never
stored, logged or put in the request summary.
"""

from __future__ import annotations

import uuid
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.secrets import decrypt_secret
from app.indexing.attempts import finish, now
from app.indexing.crossref import client
from app.indexing.crossref.deposit_xml import (
    SCHEMA_VERSION,
    assign_doi,
    build,
    preflight,
)
from app.indexing.deposit_events import CROSSREF, DOAJ, queue_after_commit
from app.models.deposit_attempt import DepositAttempt
from app.models.journal import Journal
from app.models.journal_indexing_settings import JournalIndexingSettings
from app.models.publishing import Article
from app.publishing import public
from app.publishing.service import mark_doi_registered

Outcome = Literal["done", "poll"]


def _credentials(row: JournalIndexingSettings) -> tuple[str, str]:
    return row.crossref_username, decrypt_secret(row.crossref_password_encrypted)


async def send(db: AsyncSession, attempt_id: uuid.UUID) -> Outcome:
    attempt = await db.get(DepositAttempt, attempt_id, with_for_update=True)
    if attempt is None or attempt.status != "PENDING":
        return "done"  # rolled back, or a duplicate copy of the task
    if not settings.feature_doi_registration:
        await finish(db, attempt, "FAILED", ["DOI registration is turned off."])
        return "done"
    article = await db.get(Article, attempt.article_id)
    journal = await db.get(Journal, article.journal_id)
    row = await db.get(JournalIndexingSettings, article.journal_id)
    if article.status != "PUBLISHED":
        await finish(
            db, attempt, "FAILED", ["Only a published article can be registered."]
        )
        return "done"

    data = await public.article(db, journal.short_name, article.id)
    data["primary_language"] = journal.primary_language
    password_set = row is not None and row.crossref_password_encrypted is not None
    problems = preflight(data, row, password_set)
    if problems:
        await finish(db, attempt, "FAILED", problems)
        return "done"

    had_doi = article.doi is not None
    data["doi"] = await assign_doi(db, article)
    timestamp = int(now().strftime("%Y%m%d%H%M%S%f")[:17])  # ms, always increasing
    batch_id = f"{journal.short_name}-{attempt.id.hex[:16]}"
    file_name = f"{batch_id}.xml"
    xml = build(data, row, batch_id=batch_id, timestamp=timestamp)
    attempt.doi = data["doi"]
    attempt.request_summary = {
        "batch_id": batch_id,
        "file_name": file_name,
        "doi": data["doi"],
        "schema_version": SCHEMA_VERSION,
        "timestamp": timestamp,
        "endpoint": settings.crossref_base_url,
        "doi_assigned": not had_doi,
    }
    username, password = _credentials(row)
    try:
        text = await client.submit(xml, file_name, username, password)
    except client.CrossrefRefusedError as refused:
        await finish(db, attempt, "FAILED", [refused.text], refused.text)
        return "done"
    attempt.status = "SUBMITTED"
    attempt.remote_id = file_name
    attempt.submitted_at = now()
    attempt.response_log = text
    await db.commit()
    return "poll"


async def check(db: AsyncSession, attempt_id: uuid.UUID) -> Outcome:
    attempt = await db.get(DepositAttempt, attempt_id, with_for_update=True)
    if attempt is None or attempt.status != "SUBMITTED":
        return "done"
    article = await db.get(Article, attempt.article_id)
    row = await db.get(JournalIndexingSettings, article.journal_id)
    username, password = _credentials(row)
    try:
        found = await client.result(attempt.remote_id, username, password)
    except client.CrossrefRefusedError as refused:
        await finish(db, attempt, "FAILED", [refused.text], refused.text)
        return "done"
    if not found.done:
        await db.rollback()
        return "poll"
    if found.registered:
        await mark_doi_registered(db, article.id)
        if attempt.request_summary.get("doi_assigned") and row.doaj_auto_deposit:
            # No publishing event says the DOI changed; send it to DOAJ too
            follow_up = DepositAttempt(article_id=article.id, target=DOAJ)
            db.add(follow_up)
            await db.flush()
            queue_after_commit(db.sync_session, follow_up.id, DOAJ)
        await finish(db, attempt, "REGISTERED", [], found.log)
    else:
        await finish(db, attempt, "FAILED", found.messages, found.log)
    return "done"


async def fail(db: AsyncSession, attempt_id: uuid.UUID, message: str) -> None:
    """Give up on an attempt the worker couldn't send (network, retries spent)."""
    attempt = await db.get(DepositAttempt, attempt_id, with_for_update=True)
    if attempt is not None and attempt.status == "PENDING":
        await finish(db, attempt, "FAILED", [message])


async def request(db: AsyncSession, article_id: uuid.UUID) -> DepositAttempt:
    """A manual deposit or retry (the X14 button): a new attempt, sent after
    commit."""
    attempt = DepositAttempt(article_id=article_id, target=CROSSREF)
    db.add(attempt)
    await db.flush()
    queue_after_commit(db.sync_session, attempt.id)
    await db.commit()
    return attempt
