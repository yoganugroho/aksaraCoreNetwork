"""
indexing deposit events and the handlers that start Crossref deposits
(task X11) and DOAJ pushes (X12), one per target so each has its own outbox
row. Imported by `app.events`, so they are registered in the API and in the
events worker alike.

Each handler runs for `publishing.article.published` and `.updated`, at least
once and in any order (SPEC-events R5). It only acts on the article's current
state and makes at most one attempt per event (a unique index on
`(target, event_id)`). It skips the event when a deposit is still PENDING:
that one hasn't been built yet and will send the current state anyway.
Imported articles are never deposited automatically (decision 10, X16).
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import event as sa_event
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.events.handlers import register_handler
from app.events.registry import UUID, enum_of, register_event_type
from app.models.deposit_attempt import DepositAttempt
from app.models.domain_event import DomainEvent
from app.models.journal_indexing_settings import JournalIndexingSettings
from app.models.publishing import Article
from app.publishing import events as publishing_events
from app.publishing.catalog import IMPORTED_SOURCES

logger = logging.getLogger(__name__)

DEPOSIT_SUCCEEDED = "indexing.deposit.succeeded"
DEPOSIT_FAILED = "indexing.deposit.failed"
CROSSREF = "CROSSREF"
DOAJ = "DOAJ"

for _name in (DEPOSIT_SUCCEEDED, DEPOSIT_FAILED):
    register_event_type(
        _name,
        {"article_id": UUID, "attempt_id": UUID, "target": enum_of("CROSSREF", "DOAJ")},
    )


def queue_after_commit(
    db: Session, attempt_id: uuid.UUID, target: str = CROSSREF
) -> None:
    """Send the attempt to the worker once `db` commits."""

    def _send(_session: Session) -> None:
        from app.workers.indexing_tasks import crossref_deposit, doaj_push

        task = crossref_deposit if target == CROSSREF else doaj_push
        try:
            task.delay(str(attempt_id))
        except Exception:
            # The attempt is committed and stays PENDING; the daily recheck
            # sends it (workers/indexing_tasks.recheck_submitted).
            logger.exception("Could not queue deposit attempt %s", attempt_id)

    sa_event.listen(db, "after_commit", _send, once=True)


def latest_attempt(article_id: uuid.UUID, target: str):
    """The query for an article's newest attempt at `target`."""
    return (
        select(DepositAttempt)
        .where(DepositAttempt.article_id == article_id, DepositAttempt.target == target)
        .order_by(DepositAttempt.created_at.desc(), DepositAttempt.id.desc())
        .limit(1)
    )


def _start(db: Session, event: DomainEvent, target: str) -> None:
    if not settings.feature_doi_registration:
        return
    article = db.get(Article, uuid.UUID(event.payload["article_id"]))
    if article is None or article.status != "PUBLISHED":
        return
    if article.source in IMPORTED_SOURCES:
        return
    journal_settings = db.get(JournalIndexingSettings, article.journal_id)
    toggle = "crossref_auto_deposit" if target == CROSSREF else "doaj_auto_deposit"
    if journal_settings is None or not getattr(journal_settings, toggle):
        return
    seen = db.scalar(
        select(DepositAttempt.id).where(
            DepositAttempt.target == target, DepositAttempt.event_id == event.id
        )
    )
    if seen is not None:
        return
    latest = db.scalar(latest_attempt(article.id, target))
    if latest is not None and latest.status == "PENDING":
        return
    attempt = DepositAttempt(article_id=article.id, target=target, event_id=event.id)
    db.add(attempt)
    db.flush()
    queue_after_commit(db, attempt.id, target)


def start_crossref_deposit(db: Session, event: DomainEvent) -> None:
    _start(db, event, CROSSREF)


def start_doaj_push(db: Session, event: DomainEvent) -> None:
    _start(db, event, DOAJ)


_ARTICLE_CHANGES = [
    publishing_events.ARTICLE_PUBLISHED,
    publishing_events.ARTICLE_UPDATED,
]
register_handler("indexing.crossref_deposit", _ARTICLE_CHANGES, start_crossref_deposit)
register_handler("indexing.doaj_push", _ARTICLE_CHANGES, start_doaj_push)
