"""What a Review Run and a metadata extraction share as background jobs."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from sqlalchemy.orm import Session

from app.ai_gateway import gateway
from app.ai_gateway.keys import Key
from app.ai_review import progress
from app.core.database import sync_session
from app.models.ai_job import AIJob, AIJobStatus
from app.models.ai_run import Audience
from app.models.domain_event import ActorType
from app.models.manuscript import Manuscript, ManuscriptStatus

logger = logging.getLogger(__name__)


def owner_gateway_fields(
    owner_id: uuid.UUID,
    manuscript_id: uuid.UUID,
    journal_id: uuid.UUID | None,
    personal: str,
    journal: str,
) -> dict[str, Any]:
    """The gateway context of work the manuscript's owner starts: `personal`
    in personal mode, `journal` on the journal's policy and key otherwise."""
    return {
        "assistant": journal if journal_id else personal,
        "audience": Audience.AUTHOR if journal_id else Audience.OWNER,
        "requester_type": ActorType.USER,
        "requester_id": owner_id,
        "manuscript_id": manuscript_id,
        "journal_id": journal_id,
    }


def resolve_key(provider: str | None, model: str | None) -> Key:
    """The key of the current context's calls, after the policy check: the
    journal's, or the requester's own with the model they picked."""
    key = gateway.resolve_key(provider)
    if model and gateway.current().journal_id is None:
        key = replace(key, model=model)
    return key


def run_job(
    job_id: str,
    work: Callable[[Session, AIJob], dict[str, Any]],
    *,
    last_try: bool,
    failed_event: str,
    manuscript_id: str | None = None,
) -> dict[str, Any]:
    """
    Run `work` for a job that isn't finished yet, and mark the job RUNNING.

    An error before the last try puts the job back to PENDING and is raised,
    for the task to try again. On the last try, and at once when refused (a
    refusal won't change on retry, and each retry would be another ledger
    row), the job fails, and so does the manuscript if given.
    """
    db = sync_session()
    try:
        job = db.get(AIJob, uuid.UUID(job_id))
        if job is None:
            logger.error(f"AI job {job_id} not found")
            return {"error": "Job not found"}
        if job.status in (AIJobStatus.SUCCESS, AIJobStatus.FAILED):
            return {"error": "Job already finished"}  # sent twice
        job.status = AIJobStatus.RUNNING
        db.commit()
        return work(db, job)
    except Exception as exc:
        logger.exception(f"[{job_id}] {failed_event}: {exc}")
        retry = not last_try and not isinstance(exc, gateway.AIPolicyRefused)
        _record_failure(db, job_id, exc, retry, manuscript_id)
        if retry:
            raise
        progress.publish(job_id, failed_event, {"error": str(exc)[:500]})
        return {"error": str(exc)}
    finally:
        db.close()


def _record_failure(
    db: Session, job_id: str, exc: Exception, retry: bool, manuscript_id: str | None
) -> None:
    try:
        db.rollback()  # after a database error nothing else can be written
        job = db.get(AIJob, uuid.UUID(job_id))
        if job:
            job.status = AIJobStatus.PENDING if retry else AIJobStatus.FAILED
            job.error_message = None if retry else str(exc)[:2000]
        if manuscript_id and not retry:
            manuscript = db.get(Manuscript, uuid.UUID(manuscript_id))
            if manuscript:
                manuscript.status = ManuscriptStatus.FAILED
        db.commit()
    except Exception as db_exc:
        logger.exception(f"[{job_id}] Failed to update error state: {db_exc}")
