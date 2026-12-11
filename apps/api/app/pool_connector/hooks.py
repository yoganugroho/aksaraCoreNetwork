"""
What the pool connector does when other modules act (SPEC-pool-connector R5),
registered on import from app.events. Handlers run in the worker with a
sync session; each queues `pool_tasks.tell_arn` once the session commits,
and that task makes the call, retrying while ARN can't be reached. ARN's
calls here are idempotent, so a retry never pays or refunds twice.

- `decisions.decision.sent` that isn't a revision: `release-final` for each
  funded pool job of the manuscript (the 20%, with no re-review).
- A pool assignment cancelled by the editor, or its invitation expired or
  declined: ARN cancels the job (`editor`, `late`, `abandoned`); ARN's rules
  decide the refund. Nothing is re-posted.
"""

from __future__ import annotations

import uuid

from sqlalchemy import event as sa_event
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.decisions.events import DECISION_SENT
from app.events.handlers import register_handler
from app.models.domain_event import DomainEvent
from app.models.pool import PoolJob, PoolJobStatus
from app.models.review_assignment import ReviewAssignment
from app.models.review_round import ReviewRound
from app.peer_review.events import (
    ASSIGNMENT_CANCELLED,
    ASSIGNMENT_DECLINED,
    ASSIGNMENT_EXPIRED,
)

NOT_A_REVISION = ("ACCEPT", "REJECT")
CANCEL_REASONS = {
    ASSIGNMENT_CANCELLED: "editor",
    ASSIGNMENT_EXPIRED: "late",
    ASSIGNMENT_DECLINED: "abandoned",
}


def queue_arn_call(db: Session, job: PoolJob, action: str, body: dict | None) -> None:
    """POST /jobs/{job}/{action} with the job's journal's key, once `db`
    commits."""
    args = (str(job.journal_id), str(job.id), action, body)

    def _send(_session: Session) -> None:
        from app.workers.pool_tasks import tell_arn

        tell_arn.delay(*args)

    sa_event.listen(db, "after_commit", _send, once=True)


def release_final(db: Session, event: DomainEvent) -> None:
    if not settings.feature_reviewer_pool or event.manuscript_id is None:
        return
    if event.payload.get("type") not in NOT_A_REVISION:
        return
    jobs = db.scalars(
        select(PoolJob)
        .join(ReviewRound, ReviewRound.id == PoolJob.round_id)
        .where(
            ReviewRound.manuscript_id == event.manuscript_id,
            PoolJob.status == PoolJobStatus.FUNDED.value,
        )
    )
    for job in jobs:
        queue_arn_call(db, job, "release-final", None)


def cancel_job(db: Session, event: DomainEvent) -> None:
    if not settings.feature_reviewer_pool:
        return
    a = db.get(ReviewAssignment, uuid.UUID(event.payload["assignment_id"]))
    if a is None or a.pool_job_id is None:
        return
    job = db.get(PoolJob, a.pool_job_id)
    if job is None or job.status != PoolJobStatus.FUNDED.value:
        return
    queue_arn_call(db, job, "cancel", {"reason": CANCEL_REASONS[event.type]})


register_handler("pool_connector.release_final", [DECISION_SENT], release_final)
register_handler("pool_connector.cancel_job", list(CANCEL_REASONS), cancel_job)
