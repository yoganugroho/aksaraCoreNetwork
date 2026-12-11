"""
The review assistant in the portal (SPEC-peer-review AI; task P7).

A reviewer starts the Phase 0 pipeline (`run_full_review`) on their round's
review copy: audience REVIEWER, the reviewer as requester, the journal's key
only. The gateway's rule 7 refuses anything but the confirmed review copy in
double-blind. It's offered only when the instance and the journal allow
REVIEW_ASSISTANT.

The comments are drafts on the assignment, seen by its reviewer only. The
reviewer keeps, edits or discards each one; nothing enters the review on its
own. Once every comment of a run has a choice, the run's ledger rows get
the disposition (all kept KEPT, all discarded DISCARDED, else EDITED), and
the review records that the assistant was used while any comment is kept or
edited (decision 6).
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.ai_gateway import gateway
from app.ai_gateway.ledger import record_disposition
from app.core.config import settings
from app.files.review_copy import is_releasable
from app.journal_setup.service import get_ai_policy
from app.models.ai_job import AIJob, AIJobStatus, AIJobType
from app.models.ai_run import AIRun, AIRunStatus, Audience, Disposition
from app.models.domain_event import ActorType
from app.models.file import File
from app.models.manuscript import Manuscript
from app.models.review import Review
from app.models.review_assignment import ReviewAssignment
from app.models.review_comment import ReviewComment
from app.models.review_round import ReviewRound
from app.models.user import User
from app.peer_review import reviews
from app.submissions.service import problem

ASSISTANT = "REVIEW_ASSISTANT"
# The reviewer's action → the comment's stored status
CHOICES = {"keep": "kept", "edit": "edited", "discard": "discarded"}
_USED = ("kept", "edited")
_BUSY = (AIJobStatus.PENDING, AIJobStatus.RUNNING)


def gateway_fields(
    a: ReviewAssignment, rnd: ReviewRound, journal_id: uuid.UUID, file_id: uuid.UUID
) -> dict[str, Any]:
    return {
        "assistant": ASSISTANT,
        "audience": Audience.REVIEWER,
        "requester_type": ActorType.USER,
        "requester_id": a.user_id,
        "journal_id": journal_id,
        "manuscript_id": rnd.manuscript_id,
        "version_id": rnd.version_id,
        "input_file_id": file_id,
    }


def gateway_fields_sync(
    db: Session, assignment_id: uuid.UUID, file_id: uuid.UUID | None
) -> dict[str, Any]:
    """The worker's side: the context of a reviewer's run."""
    a = db.get(ReviewAssignment, assignment_id)
    rnd = db.get(ReviewRound, a.round_id)
    m = db.get(Manuscript, rnd.manuscript_id)
    return gateway_fields(a, rnd, m.journal_id, file_id)


async def offered(db: AsyncSession, m: Manuscript) -> bool:
    """Shown in the portal only when the instance and the journal allow it."""
    if not settings.feature_ai_reviewer:
        return False
    policy = await get_ai_policy(db, m.journal_id)
    return (
        policy is not None
        and policy.ai_enabled
        and ASSISTANT in policy.allowed_assistants
    )


async def _latest_job(db: AsyncSession, a: ReviewAssignment) -> AIJob | None:
    return (
        await db.execute(
            select(AIJob)
            .where(AIJob.assignment_id == a.id)
            .order_by(AIJob.created_at.desc())
            .limit(1)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def start(db: AsyncSession, assignment_id: uuid.UUID, user: User) -> AIJob:
    """Check the policy here (a refusal is a 403) and queue the run."""
    a, rnd, m = await reviews._writable(db, assignment_id, user)
    copy = (
        await db.get(File, rnd.review_copy_file_id) if rnd.review_copy_file_id else None
    )
    if copy is None or not is_releasable(copy):
        raise problem(
            409,
            "no-review-copy",
            "No Review Copy",
            "The review copy isn't ready yet",
        )
    job = await _latest_job(db, a)
    if job is not None and job.status in _BUSY:
        raise problem(
            409,
            "assistant-running",
            "Assistant Running",
            "The assistant is already reading this paper",
        )
    fields = gateway_fields(a, rnd, m.journal_id, copy.id)
    await run_in_threadpool(lambda: gateway.check(**fields))

    job = AIJob(manuscript_id=m.id, job_type=AIJobType.FULL_REVIEW, assignment_id=a.id)
    db.add(job)
    await db.commit()
    await db.refresh(job)

    from app.workers.ai_tasks import run_full_review

    run_full_review.delay(
        str(job.id),
        str(m.id),
        copy.storage_key,
        None,
        None,
        None,
        str(m.owner_id),
        str(a.id),
        str(copy.id),
    )
    return job


async def view(
    db: AsyncSession, assignment_id: uuid.UUID, user: User
) -> tuple[bool, AIJob | None, list[ReviewComment]]:
    """Whether it's offered, the latest run and its comments."""
    a, _, m = await reviews._own(db, assignment_id, user)
    job = await _latest_job(db, a)
    comments: list[ReviewComment] = []
    if job is not None and job.status == AIJobStatus.SUCCESS:
        comments = await _comments(db, a, job.id)
    return await offered(db, m), job, comments


async def _comments(
    db: AsyncSession, a: ReviewAssignment, job_id: uuid.UUID
) -> list[ReviewComment]:
    rows = await db.execute(
        select(ReviewComment)
        .where(ReviewComment.assignment_id == a.id, ReviewComment.job_id == job_id)
        .order_by(ReviewComment.created_at, ReviewComment.id)
        .execution_options(populate_existing=True)
    )
    return list(rows.scalars())


def disposition_of(statuses: list[str]) -> Disposition:
    if all(s == "kept" for s in statuses):
        return Disposition.KEPT
    if all(s == "discarded" for s in statuses):
        return Disposition.DISCARDED
    return Disposition.EDITED


async def choose(
    db: AsyncSession,
    assignment_id: uuid.UUID,
    user: User,
    comment_id: uuid.UUID,
    action: str,
    text: str | None,
) -> ReviewComment:
    a, _, _ = await reviews._writable(db, assignment_id, user)
    comment = await db.get(ReviewComment, comment_id)
    if comment is None or comment.assignment_id != a.id:
        raise problem(404, "not-found", "Not Found", "No such comment")
    if action == "edit" and not (text or "").strip():
        raise problem(422, "validation", "Invalid Choice", "Give the edited text")
    comment.status = CHOICES[action]
    comment.edited_text = text if action == "edit" else None
    await db.flush()

    # Decision 6: the review records the assistant while any comment is used
    used = await db.scalar(
        select(ReviewComment.id)
        .where(ReviewComment.assignment_id == a.id, ReviewComment.status.in_(_USED))
        .limit(1)
    )
    review = await reviews._review(db, a)
    if review is None:
        review = Review(id=uuid.uuid4(), assignment_id=a.id, answers={})
        db.add(review)
    review.assistant_used = used is not None

    # The run's disposition, once every comment of it has a choice
    statuses = [c.status for c in await _comments(db, a, comment.job_id)]
    if "pending" not in statuses:
        disposition = disposition_of(statuses)
        runs = await db.execute(
            select(AIRun.id).where(
                AIRun.job_id == comment.job_id,
                AIRun.status == AIRunStatus.SUCCEEDED,
            )
        )
        for run_id in list(runs.scalars()):
            await record_disposition(db, run_id, disposition, by=user.id)
    await db.commit()
    await db.refresh(comment)
    return comment
