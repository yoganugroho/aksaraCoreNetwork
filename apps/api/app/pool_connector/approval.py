"""
The editor's pool actions on a submitted review (SPEC-pool-connector R5):
"Approve for payment" (an optional 1–5 rating), "Ask for one revision" (a
reason the reviewer sees) and, after that revision, "Reject review". Each is
one call to ARN (criterion 7), made after the local checks and before the
local change is committed: if ARN refuses or can't be reached, nothing
changes here.

ARN's round is the review's place in the job: 1 for the review of the
round the job was posted in, 2 for the re-review in the next round (the
re-invitation carries the same job, `peer_review.invitations`). Approving
round 2 pays the remaining 20% (criterion 8). Rounds 3 and later are ARN
add-on jobs, which this module doesn't post yet.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.events import Actor
from app.models.pool import PoolJob, PoolJobStatus
from app.models.review import Review
from app.models.review_assignment import AssignmentStatus, ReviewAssignment
from app.models.review_round import ReviewRound
from app.models.user import User
from app.peer_review import invitations, reviews
from app.pool_connector.client import ArnClient, ArnError
from app.pool_connector.jobs import arn_problem
from app.submissions.service import problem

_STATUS = {s.value.lower(): s.value for s in PoolJobStatus}


async def _pool_review(
    db: AsyncSession, assignment_id: uuid.UUID, user: User
) -> tuple[ReviewAssignment, PoolJob, int]:
    """(assignment, its job, ARN's round) for the handling editor or EIC."""
    a, rnd, _ = await invitations.assignment_for_editor(db, assignment_id, user)
    job = await db.get(PoolJob, a.pool_job_id) if a.pool_job_id else None
    if job is None:
        raise problem(
            409,
            "not-a-pool-review",
            "Not a Pool Review",
            "This reviewer isn't from the pool",
        )
    posted = await db.get(ReviewRound, job.round_id)
    arn_round = rnd.number - posted.number + 1
    if arn_round > 2:
        raise problem(
            409,
            "add-on-round",
            "Add-on Round",
            "A third round with a pool reviewer is an add-on job on Aksara Review, which "
            "can't be posted from here yet",
        )
    return a, job, arn_round


def _submitted(a: ReviewAssignment) -> None:
    if a.status != AssignmentStatus.SUBMITTED.value:
        raise problem(
            409,
            "review-not-submitted",
            "Not Submitted",
            "The review isn't submitted yet",
        )


async def _call(arn: ArnClient, path: str, body: dict | None, job: PoolJob) -> dict:
    try:
        answer = await arn.request("POST", path, json=body)
    except ArnError as exc:
        if exc.status == 409:
            raise problem(
                409, f"arn-{exc.code}", "Refused by Aksara Review", exc.message
            ) from exc
        raise arn_problem(exc) from exc
    status = _STATUS.get(str(answer.get("status", "")).lower())
    if status:
        job.status = status
    return answer


async def approve(
    db: AsyncSession, assignment_id: uuid.UUID, user: User, *, rating: int | None
) -> PoolJob:
    a, job, arn_round = await _pool_review(db, assignment_id, user)
    _submitted(a)
    arn = await _arn(db, job)
    body: dict = {"round": arn_round}
    if rating is not None:
        body["rating"] = rating
    await _call(arn, f"/jobs/{job.id}/approve", body, job)
    await db.commit()
    return job


async def request_revision(
    db: AsyncSession, assignment_id: uuid.UUID, user: User, *, reason: str
) -> PoolJob:
    """Reopen the review for its one replacement (PC7), and tell ARN."""
    a, job, arn_round = await _pool_review(db, assignment_id, user)
    _submitted(a)
    await reviews.reopen_for_replacement(
        db, a, reason=reason, actor=Actor.user(user.id)
    )
    try:
        arn = await _arn(db, job)
        await _call(
            arn,
            f"/jobs/{job.id}/revision-request",
            {"round": arn_round, "reason": reason},
            job,
        )
    except Exception:
        # ARN didn't take it: the review isn't reopened either
        await db.rollback()
        raise
    await db.commit()
    return job


async def reject(
    db: AsyncSession, assignment_id: uuid.UUID, user: User, *, reason: str
) -> PoolJob:
    """The replacement is still unusable: nothing is paid for the round and
    ARN refunds the journal (ARN's dispute rules apply from there)."""
    a, job, arn_round = await _pool_review(db, assignment_id, user)
    _submitted(a)
    reviews_so_far = await db.scalar(
        select(func.count(Review.id)).where(Review.assignment_id == a.id)
    )
    if reviews_so_far < 2:
        raise problem(
            409,
            "revision-first",
            "Ask for a Revision First",
            "A review can be rejected only after its one revision",
        )
    arn = await _arn(db, job)
    await _call(
        arn,
        f"/jobs/{job.id}/reject-review",
        {"round": arn_round, "reason": reason},
        job,
    )
    await db.commit()
    return job


async def _arn(db: AsyncSession, job: PoolJob) -> ArnClient:
    try:
        return await ArnClient.for_journal(db, job.journal_id)
    except ArnError as exc:
        raise arn_problem(exc) from exc
