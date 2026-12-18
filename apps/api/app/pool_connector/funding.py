"""
Confirming a pool reviewer, and what ARN's funding messages do
(SPEC-pool-connector R4).

- Confirm: the handling editor or EIC picks one current applicant. An author
  is refused (criterion 3); the authors' excluded list needs the editor to
  confirm, as in `peer-review`. ARN then reveals the journal's name to that
  reviewer and asks the journal to pay; the job awaits funding, with ARN's
  pay link shown to the journal manager and the EIC. A free job instead
  awaits the reviewer's acceptance on ARN; nothing is paid.
- `job.funded`, or `job.accepted` on a free job: the reviewer gets a normal
  `peer-review` invitation, with the job attached. Nothing reaches them before it: no invitation, no review copy
  (criterion 4). The rules every invitation keeps still apply; if one fails
  (the round was closed meanwhile, say), nobody is invited and
  `pool_connector.invitation.failed` says why.
- `job.expired`: the job shows expired; nobody is invited (webhooks.py).
- `job.cancelled` with `reposted`: the reviewer declined a free job; it is
  open again with the other applicants (webhooks.py).
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.events import Actor, emit
from app.models.pool import PoolJob, PoolJobStatus
from app.models.review_round import ReviewRound
from app.models.user import User
from app.peer_review import invitations
from app.pool_connector.client import ArnClient, ArnError
from app.pool_connector.events import (
    INVITATION_FAILED,
    INVITATION_FAILURE_REASONS,
    JOB_CONFIRMED,
)
from app.pool_connector.jobs import arn_problem, editor_job, screen
from app.submissions.service import problem

logger = logging.getLogger(__name__)

# Confirmed, before the reviewer is invited
CONFIRMED = (
    PoolJobStatus.AWAITING_FUNDING.value,
    PoolJobStatus.AWAITING_ACCEPTANCE.value,
)


async def confirm(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    number: int,
    job_id: uuid.UUID,
    user: User,
    *,
    reviewer_id: uuid.UUID,
    confirm_warnings: bool,
) -> PoolJob:
    m, job = await editor_job(db, manuscript_id, number, job_id, user)
    if job.status in CONFIRMED and job.confirmed_reviewer_id == reviewer_id:
        return job  # confirmed already: an editor's retry
    if job.status != PoolJobStatus.OPEN.value:
        raise problem(
            409, "job-not-open", "Job Not Open", "Only an open job is confirmed"
        )
    try:
        arn = await ArnClient.for_journal(db, job.journal_id)
        found = await arn.request("GET", f"/jobs/{job.id}/applicants")
    except ArnError as exc:
        raise arn_problem(exc) from exc
    card = next(
        (
            c
            for c in found.get("applicants", [])
            if str(c.get("reviewer_id")) == str(reviewer_id)
        ),
        None,
    )
    if card is None:
        raise problem(
            409, "not-an-applicant", "Not an Applicant", "This reviewer hasn't applied"
        )
    blocked, warnings = await screen(db, m, card)
    if blocked:
        raise problem(422, "author-cannot-review", "Author Can't Review", blocked)
    if warnings and not confirm_warnings:
        exc = problem(409, "confirm-needed", "Please Confirm", " ".join(warnings))
        exc.detail["warnings"] = warnings
        raise exc
    try:
        answer = await arn.request(
            "POST", f"/jobs/{job.id}/confirm", json={"reviewer_id": str(reviewer_id)}
        )
    except ArnError as exc:
        if exc.status == 409:
            raise problem(
                409, f"arn-{exc.code}", "Refused by Aksara Review", exc.message
            ) from exc
        raise arn_problem(exc) from exc

    job.status = (
        PoolJobStatus.AWAITING_ACCEPTANCE.value
        if job.free
        else PoolJobStatus.AWAITING_FUNDING.value
    )
    job.confirmed_reviewer_id = reviewer_id
    job.confirmed_orcid = card.get("orcid")
    job.confirmed_name = str(card.get("name") or "")[:300]
    job.confirmed_by = user.id
    job.pay_url = answer.get("pay_url")
    job.funding_deadline = _when(answer.get("funding_deadline"))
    job.acceptance_deadline = _when(answer.get("acceptance_deadline"))
    emit(
        db,
        JOB_CONFIRMED,
        actor=Actor.user(user.id),
        journal_id=job.journal_id,
        manuscript_id=m.id,
        payload={"pool_job_id": job.id},
    )
    await db.flush()
    return job


def _when(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


async def on_funded(db: AsyncSession, job: PoolJob, event: dict) -> None:
    """ARN's `job.funded` (round 1; add-on rounds are PC8's): invite the
    reviewer through `peer-review`, with the email ARN sends only now."""
    job.status = PoolJobStatus.FUNDED.value
    job.pay_url = None
    await _invite(db, job, event)


async def on_accepted(db: AsyncSession, job: PoolJob, event: dict) -> None:
    """ARN's `job.accepted`: the reviewer accepted a free job, and is invited
    as on `job.funded`."""
    job.status = PoolJobStatus.ACCEPTED.value
    job.acceptance_deadline = None
    await _invite(db, job, event)


async def _invite(db: AsyncSession, job: PoolJob, event: dict) -> None:
    data = event.get("data") or {}
    if data.get("round", 1) != 1:
        logger.info(
            "pool: job %s funded for round %s; left to PC8", job.id, data.get("round")
        )
        return
    reviewer = data.get("reviewer") or {}
    rnd = await db.get(ReviewRound, job.round_id)
    email = str(reviewer.get("email") or "").strip()
    if "@" not in email:
        # The contract always sends it; never invite a guess
        _failed(db, job, rnd, "no-email")
        return
    try:
        await invitations.invite_from_pool(
            db,
            rnd,
            email=email,
            name=str(reviewer.get("name") or job.confirmed_name or ""),
            pool_job_id=job.id,
            invited_by=job.confirmed_by,
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        reason = str(detail.get("type", "")).rsplit("/", 1)[-1]
        _failed(
            db, job, rnd, reason if reason in INVITATION_FAILURE_REASONS else "refused"
        )


def _failed(db: AsyncSession, job: PoolJob, rnd: ReviewRound, reason: str) -> None:
    logger.warning("pool: job %s ready but not invited: %s", job.id, reason)
    emit(
        db,
        INVITATION_FAILED,
        actor=Actor.system(),
        journal_id=job.journal_id,
        manuscript_id=rnd.manuscript_id,
        payload={"pool_job_id": job.id, "reason": reason},
    )
