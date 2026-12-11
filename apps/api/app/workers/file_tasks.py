"""
Review-copy processing (SPEC-files R4), on the `files` queue.

Queued after the caller commits, by create_review_copy and for every
reviewer attachment upload. The work itself is
app.files.review_copy.process_review_copy; this task only opens a session
and storage, and retries when storage or the database is briefly away.
"""

import uuid

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.files import review_copy
from app.files.identity_scan import Identity
from app.services.storage_service import StorageService
from app.workers.celery_app import celery_app

_sessions: sessionmaker[Session] | None = None


def _session() -> Session:
    global _sessions
    if _sessions is None:
        _sessions = sessionmaker(create_engine(settings.database_url_sync))
    return _sessions()


@celery_app.task(
    name="app.workers.file_tasks.process_review_copy",
    autoretry_for=(Exception,),
    retry_backoff=30,
    max_retries=5,
)
def process_review_copy(file_id: str, identities: list[list[str]] | None) -> None:
    """identities None: a reviewer attachment, stripped but not scanned."""
    with _session() as db:
        review_copy.process_review_copy(
            db,
            uuid.UUID(file_id),
            None
            if identities is None
            else [Identity(kind, value) for kind, value in identities],
            StorageService(),
        )
