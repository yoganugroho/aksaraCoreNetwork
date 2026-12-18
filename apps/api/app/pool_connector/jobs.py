"""
Posting a review job to ARN from a round (SPEC-pool-connector R2), and its
applicants, search and invitations (R3).

The handling editor or the editor-in-chief posts it; an editor who is an
author of the manuscript can't see it as staff, so gets 404, as in
`peer-review`. The round must be open and its review copy released, since a
funded job turns into a normal `peer-review` invitation (R4).

The request to ARN is the listing (`schemas_listing.Listing`) and nothing
else: the editor's field, keywords, the manuscript's language, fee (or free)
and deadline, a job id made here, and the journal's country as ARN holds it
(from ARN's ping with the journal's key). Only a journal ARN allows free jobs
can post one; ARN checks that. The row is written only once ARN has the job.
"""

from __future__ import annotations

import uuid

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.editorial_workflow.assignments import visible
from app.editorial_workflow.state import is_handling_editor
from app.events import Actor, emit
from app.files.review_copy import is_releasable
from app.models.contributor import Contributor
from app.models.file import File
from app.models.journal import Journal
from app.models.journal_membership import RoleEnum
from app.models.manuscript import Manuscript
from app.models.pool import PoolJob, PoolJobStatus
from app.models.review_round import ReviewRound
from app.models.reviewer_suggestion import ReviewerSuggestion
from app.models.user import User
from app.pool_connector.client import ArnClient, ArnError
from app.pool_connector.events import JOB_POSTED
from app.pool_connector.schemas_listing import Listing
from app.submissions.service import problem


async def editor_round(
    db: AsyncSession, manuscript_id: uuid.UUID, number: int, user: User
) -> tuple[Manuscript, ReviewRound]:
    """The handling editor's or EIC's open round (R2)."""
    m, roles = await visible(db, manuscript_id, user, lock=True)
    if RoleEnum.EDITOR_IN_CHIEF not in roles and not await is_handling_editor(
        db, m, user.id
    ):
        raise problem(
            403,
            "forbidden",
            "Forbidden",
            "Only the handling editor or editor-in-chief can do this",
        )
    rnd = (
        await db.execute(
            select(ReviewRound).where(
                ReviewRound.manuscript_id == m.id, ReviewRound.number == number
            )
        )
    ).scalar_one_or_none()
    if rnd is None:
        raise problem(404, "not-found", "Not Found", "No such review round")
    return m, rnd


def arn_problem(exc: ArnError):
    """ARN's refusal, for the editor."""
    if exc.code in ("not_configured", "not_connected"):
        return problem(
            409,
            "pool-not-connected",
            "Not Connected",
            "This journal isn't connected to the reviewer pool. Its manager "
            "connects it in the journal's settings.",
        )
    if exc.status == 422:
        return problem(422, f"arn-{exc.code}", "Refused by Aksara Review", exc.message)
    return problem(502, "arn-unavailable", "Reviewer Pool Unavailable", exc.message)


async def post_job(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    number: int,
    user: User,
    *,
    field: str,
    keywords: list[str],
    language: str,
    free: bool,
    fee_cents: int | None,
    deadline_days: int,
) -> PoolJob:
    m, rnd = await editor_round(db, manuscript_id, number, user)
    if rnd.closed_at is not None:
        raise problem(
            409, "round-closed", "Round Closed", "Reopen the round to post a job"
        )
    copy = (
        await db.get(File, rnd.review_copy_file_id) if rnd.review_copy_file_id else None
    )
    if copy is None or not is_releasable(copy):
        raise problem(
            409,
            "review-copy-not-released",
            "Review Copy Not Released",
            "Confirm the review copy before posting a job",
        )
    try:
        arn = await ArnClient.for_journal(db, m.journal_id)
        country = (await arn.ping())["journal_country"]
        listing = Listing(
            job_id=uuid.uuid4(),
            field=field,
            keywords=keywords,
            country=country,
            language=language,
            free=free,
            fee_cents=fee_cents,
            deadline_days=deadline_days,
        )
        answer = await arn.request("POST", "/jobs", json=listing.to_arn())
    except ArnError as exc:
        raise arn_problem(exc) from exc
    except ValidationError as exc:
        raise problem(
            422, "bad-listing", "Unprocessable", exc.errors()[0]["msg"]
        ) from exc

    job = PoolJob(
        id=listing.job_id,
        journal_id=m.journal_id,
        round_id=rnd.id,
        field=listing.field,
        keywords=listing.keywords,
        country=listing.country,
        language=listing.language,
        free=listing.free,
        fee_cents=listing.fee_cents,
        deadline_days=listing.deadline_days,
        status=PoolJobStatus(str(answer.get("status", "open")).upper()).value,
        posted_by=user.id,
    )
    db.add(job)
    emit(
        db,
        JOB_POSTED,
        actor=Actor.user(user.id),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={
            "pool_job_id": job.id,
            "round_id": rnd.id,
            "free": job.free,
            "fee_cents": job.fee_cents or 0,
            "deadline_days": job.deadline_days,
        },
    )
    await db.flush()
    return job


# ----- Applicants, search and invitations (R3) -----


async def editor_job(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    number: int,
    job_id: uuid.UUID,
    user: User,
) -> tuple[Manuscript, PoolJob]:
    """A job of the editor's round, or 404."""
    m, rnd = await editor_round(db, manuscript_id, number, user)
    job = await db.get(PoolJob, job_id)
    if job is None or job.round_id != rnd.id:
        raise problem(404, "not-found", "Not Found", "No such pool job")
    return m, job


async def author_orcids(db: AsyncSession, m: Manuscript) -> set[str]:
    """Every ORCID iD of the manuscript's authors: contributors' and the
    accounts linked to them, and the submitter's."""
    rows = await db.execute(
        select(Contributor.orcid_id, User.orcid_id)
        .outerjoin(User, User.id == Contributor.user_id)
        .where(Contributor.manuscript_id == m.id)
    )
    found = {i for row in rows for i in row if i}
    owner = await db.get(User, m.owner_id)
    if owner is not None and owner.orcid_id:
        found.add(owner.orcid_id)
    return {i.upper() for i in found}


async def screen(
    db: AsyncSession, m: Manuscript, card: dict
) -> tuple[str | None, list[str]]:
    """(why they can't be confirmed, or None; warnings) for a pool reviewer.
    An author can't review (criterion 3); the authors' excluded list warns,
    matched by name as `peer-review` does (ARN gives no email before
    funding)."""
    orcid = str(card.get("orcid") or "").upper()
    if orcid and orcid in await author_orcids(db, m):
        return "An author of this manuscript can't review it.", []
    warnings = []
    name = str(card.get("name") or "").strip().lower()
    excluded = await db.execute(
        select(ReviewerSuggestion.id).where(
            ReviewerSuggestion.manuscript_id == m.id,
            ReviewerSuggestion.kind == "EXCLUDED",
            func.lower(ReviewerSuggestion.name) == name,
        )
    )
    if name and excluded.first():
        warnings.append("The authors asked that this reviewer not be invited.")
    return None, warnings


async def applicants(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    number: int,
    job_id: uuid.UUID,
    user: User,
) -> list[dict]:
    """ARN's applicants, as ARN returns them, each with Core's screening."""
    m, job = await editor_job(db, manuscript_id, number, job_id, user)
    try:
        arn = await ArnClient.for_journal(db, job.journal_id)
        answer = await arn.request("GET", f"/jobs/{job.id}/applicants")
    except ArnError as exc:
        raise arn_problem(exc) from exc
    out = []
    for card in answer.get("applicants", []):
        blocked, warnings = await screen(db, m, card)
        out.append({**card, "blocked": blocked, "warnings": warnings})
    return out


async def invite(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    number: int,
    job_id: uuid.UUID,
    user: User,
    *,
    reviewer_id: uuid.UUID,
) -> None:
    """Ask ARN to invite a pool reviewer; they answer on ARN, and an
    acceptance arrives as `application.received`."""
    _, job = await editor_job(db, manuscript_id, number, job_id, user)
    if job.status != PoolJobStatus.OPEN.value:
        raise problem(
            409, "job-not-open", "Job Not Open", "Only an open job takes invitations"
        )
    try:
        arn = await ArnClient.for_journal(db, job.journal_id)
        await arn.request(
            "POST", f"/jobs/{job.id}/invite", json={"reviewer_id": str(reviewer_id)}
        )
    except ArnError as exc:
        if exc.status == 409:
            raise problem(
                409, f"arn-{exc.code}", "Refused by Aksara Review", exc.message
            ) from exc
        raise arn_problem(exc) from exc


async def search(
    db: AsyncSession,
    journal_id: uuid.UUID,
    *,
    topic: str,
    field: str | None,
    limit: int,
    cursor: str | None,
) -> dict:
    """ARN's approved reviewers by topic, as ARN ranks them (PC11 may re-rank
    them with the reviewer finder)."""
    params: dict = {"topic": topic, "limit": limit}
    if field:
        params["field"] = field
    if cursor:
        params["cursor"] = cursor
    try:
        arn = await ArnClient.for_journal(db, journal_id)
        return await arn.request("GET", "/reviewers/search", params=params)
    except ArnError as exc:
        raise arn_problem(exc) from exc


async def fields(db: AsyncSession, journal_id: uuid.UUID) -> dict:
    """What the job form offers (R2): ARN's fixed field list, each with its
    suggested fee range, and the floor; whether ARN lets this journal post
    free jobs; and the journal's languages, for the manuscript's language."""
    try:
        arn = await ArnClient.for_journal(db, journal_id)
        found = await arn.request("GET", "/fields")
        allowed = (await arn.request("GET", "/ping")).get("free_jobs_allowed")
    except ArnError as exc:
        raise arn_problem(exc) from exc
    journal = await db.get(Journal, journal_id)
    languages = [journal.primary_language] if journal.primary_language else []
    languages += [lang for lang in journal.other_languages if lang not in languages]
    return {**found, "free_jobs_allowed": allowed is True, "languages": languages}


# Who sees "Pay on ARN" (R4): the people who can get the journal to pay
PAYERS = frozenset({RoleEnum.JOURNAL_MANAGER, RoleEnum.EDITOR_IN_CHIEF})


async def round_jobs(
    db: AsyncSession, manuscript_id: uuid.UUID, number: int, user: User
) -> tuple[list[PoolJob], bool]:
    """The round's pool jobs, for staff who can see the manuscript, and
    whether this viewer sees the pay link."""
    m, roles = await visible(db, manuscript_id, user)
    rnd = (
        await db.execute(
            select(ReviewRound).where(
                ReviewRound.manuscript_id == m.id, ReviewRound.number == number
            )
        )
    ).scalar_one_or_none()
    if rnd is None:
        raise problem(404, "not-found", "Not Found", "No such review round")
    found = await db.scalars(
        select(PoolJob).where(PoolJob.round_id == rnd.id).order_by(PoolJob.created_at)
    )
    return list(found), bool(roles & PAYERS)


async def sees_pay_link(db: AsyncSession, manuscript_id: uuid.UUID, user: User) -> bool:
    _, roles = await visible(db, manuscript_id, user)
    return bool(roles & PAYERS)
