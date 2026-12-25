"""
editorial-workflow background work: the AI submission check (task W5).

One call per task, and no retries: the gateway records every attempt in the
ledger, so a retry would be a second run the editor didn't ask for.
"""

import logging
import uuid

from app.core.database import sync_session
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="app.workers.workflow_tasks.run_submission_check", acks_late=True)
def run_submission_check(
    manuscript_id: str,
    version_id: str,
    file_id: str,
    requester_id: str,
    check_id: str | None = None,  # None: sent before this was added
) -> None:
    from app.editorial_workflow.submission_check import run_sync

    db = sync_session()
    try:
        run_sync(
            db,
            uuid.UUID(manuscript_id),
            uuid.UUID(version_id),
            uuid.UUID(file_id),
            uuid.UUID(requester_id),
            uuid.UUID(check_id) if check_id else None,
        )
    except Exception as exc:  # already in the ledger as REFUSED or FAILED
        logger.warning("workflow.submission_check.failed: %s", type(exc).__name__)
    finally:
        db.close()
