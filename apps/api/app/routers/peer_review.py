"""
Review rounds, for the handling editor and the editor-in-chief
(SPEC-peer-review R1, task P2). The workflow checks the roles of every state
change; anyone who can't see the manuscript as staff gets 404.

    GET  /manuscripts/{id}/rounds
    POST /manuscripts/{id}/rounds                  start the next round
    POST /manuscripts/{id}/rounds/{n}/close        {reason}: needed with no review in
    POST /manuscripts/{id}/rounds/{n}/reopen       the latest round, to invite more
    GET  /manuscripts/{id}/rounds/{n}/invitations
    POST /manuscripts/{id}/rounds/{n}/invitations  invite by email (R2)
    POST /review-assignments/{id}/cancel | resend | extend
    GET  /manuscripts/{id}/reviews                 every review, with names (R5)
"""

import uuid
from collections import Counter

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser
from app.editorial_workflow.assignments import visible
from app.files.review_copy import is_releasable
from app.files.service import download_name
from app.models.file import File
from app.models.manuscript_version import ManuscriptVersion
from app.models.pool import PoolJob
from app.models.review_assignment import AssignmentStatus, ReviewAssignment
from app.models.review_round import ReviewRound
from app.peer_review import invitations, reviews, rounds
from app.schemas.peer_review import (
    AssignmentView,
    CloseRoundIn,
    ExtendIn,
    InviteIn,
    ReviewFileView,
    ReviewView,
    RoundView,
)

router = APIRouter(tags=["peer-review"])


async def _views(db: AsyncSession, items: list[ReviewRound]) -> list[RoundView]:
    if not items:
        return []
    versions = dict(
        (
            await db.execute(
                select(ManuscriptVersion.id, ManuscriptVersion.number).where(
                    ManuscriptVersion.id.in_([r.version_id for r in items])
                )
            )
        ).all()
    )
    copy_ids = [r.review_copy_file_id for r in items if r.review_copy_file_id]
    copies = {
        f.id: f
        for f in (
            await db.execute(
                select(File)
                .where(File.id.in_(copy_ids))
                .execution_options(populate_existing=True)
            )
        ).scalars()
    }
    counts = Counter(
        (
            await db.execute(
                select(ReviewAssignment.round_id, ReviewAssignment.status).where(
                    ReviewAssignment.round_id.in_([r.id for r in items])
                )
            )
        ).all()
    )

    def n(round_id, *statuses):
        return sum(counts[(round_id, s.value)] for s in statuses)

    out = []
    for r in items:
        copy = copies.get(r.review_copy_file_id)
        out.append(
            RoundView(
                id=r.id,
                number=r.number,
                version_number=versions[r.version_id],
                blind_mode=r.blind_mode,
                review_copy_file_id=r.review_copy_file_id,
                review_copy_status=copy.anon_status.value
                if copy and copy.anon_status
                else None,
                releasable=bool(copy and is_releasable(copy)),
                started_at=r.started_at,
                closed_at=r.closed_at,
                close_reason=r.close_reason,
                reopened_at=r.reopened_at,
                invited=n(r.id, AssignmentStatus.INVITED),
                accepted=n(r.id, AssignmentStatus.ACCEPTED),
                submitted=n(r.id, AssignmentStatus.SUBMITTED),
            )
        )
    return out


@router.get("/manuscripts/{manuscript_id}/rounds", response_model=list[RoundView])
async def list_rounds(
    manuscript_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> list[RoundView]:
    m, _ = await visible(db, manuscript_id, user)
    return await _views(db, await rounds.rounds_of(db, m.id))


@router.post(
    "/manuscripts/{manuscript_id}/rounds",
    response_model=RoundView,
    status_code=status.HTTP_201_CREATED,
)
async def start_round(
    manuscript_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> RoundView:
    (view,) = await _views(db, [await rounds.start_round(db, manuscript_id, user)])
    return view


@router.post(
    "/manuscripts/{manuscript_id}/rounds/{number}/close", response_model=RoundView
)
async def close_round(
    manuscript_id: uuid.UUID,
    number: int,
    body: CloseRoundIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> RoundView:
    (view,) = await _views(
        db, [await rounds.close_round(db, manuscript_id, number, user, body.reason)]
    )
    return view


@router.post(
    "/manuscripts/{manuscript_id}/rounds/{number}/reopen", response_model=RoundView
)
async def reopen_round(
    manuscript_id: uuid.UUID,
    number: int,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> RoundView:
    (view,) = await _views(
        db, [await rounds.reopen_round(db, manuscript_id, number, user)]
    )
    return view


# ── Invitations (R2) ────────────────────────────────────────────────────────


def _assignment_view(
    a: ReviewAssignment, alias: int | None, *, free: bool = False
) -> AssignmentView:
    return AssignmentView(
        id=a.id,
        invited_email=a.invited_email,
        invited_name=a.invited_name,
        status=a.status,
        alias=f"Reviewer {alias}" if alias else None,
        invited_at=a.invited_at,
        responded_at=a.responded_at,
        due_at=a.due_at,
        editor_message=a.editor_message,
        decline_reason=a.decline_reason,
        suggested_alternate=a.suggested_alternate,
        reminders_sent=a.reminders_sent,
        pool_job_id=a.pool_job_id,
        pool_job_free=free,
        revision_reason=a.revision_reason,
    )


@router.get(
    "/manuscripts/{manuscript_id}/rounds/{number}/invitations",
    response_model=list[AssignmentView],
)
async def list_invitations(
    manuscript_id: uuid.UUID,
    number: int,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> list[AssignmentView]:
    rows = await invitations.list_invitations(db, manuscript_id, number, user)
    jobs = {a.pool_job_id for a, _ in rows if a.pool_job_id}
    free = (
        set(
            await db.scalars(
                select(PoolJob.id).where(PoolJob.id.in_(jobs), PoolJob.free)
            )
        )
        if jobs
        else set()
    )
    return [_assignment_view(a, alias, free=a.pool_job_id in free) for a, alias in rows]


@router.post(
    "/manuscripts/{manuscript_id}/rounds/{number}/invitations",
    response_model=AssignmentView,
    status_code=status.HTTP_201_CREATED,
)
async def invite(
    manuscript_id: uuid.UUID,
    number: int,
    body: InviteIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> AssignmentView:
    a = await invitations.invite(
        db,
        manuscript_id,
        number,
        user,
        email=body.email,
        name=body.name,
        message=body.message,
        confirm=body.confirm,
    )
    return _assignment_view(a, None)


@router.post(
    "/review-assignments/{assignment_id}/cancel", response_model=AssignmentView
)
async def cancel_invitation(
    assignment_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> AssignmentView:
    return _assignment_view(await invitations.cancel(db, assignment_id, user), None)


@router.post(
    "/review-assignments/{assignment_id}/resend", response_model=AssignmentView
)
async def resend_invitation(
    assignment_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> AssignmentView:
    return _assignment_view(await invitations.resend(db, assignment_id, user), None)


@router.post(
    "/review-assignments/{assignment_id}/extend", response_model=AssignmentView
)
async def extend_due_date(
    assignment_id: uuid.UUID,
    body: ExtendIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> AssignmentView:
    return _assignment_view(
        await invitations.extend(db, assignment_id, user, body.due_at), None
    )


# ── Reviews, for the handling editor and EIC (R5) ───────────────────────────


@router.get("/manuscripts/{manuscript_id}/reviews", response_model=list[ReviewView])
async def manuscript_reviews(
    manuscript_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> list[ReviewView]:
    out = []
    for (
        round_number,
        version_number,
        a,
        reviewer,
        alias,
        review,
        files,
    ) in await reviews.reviews_for_editor(db, manuscript_id, user):
        out.append(
            ReviewView(
                assignment_id=a.id,
                round_number=round_number,
                alias=f"Reviewer {alias}" if alias else None,
                reviewer_name=reviewer.full_name,
                reviewer_email=reviewer.email,
                status=a.status,
                recommendation=review.recommendation,
                comments_to_author=review.comments_to_author,
                confidential_comments=review.confidential_comments,
                answers=review.answers or {},
                assistant_used=review.assistant_used,
                submitted_at=review.submitted_at,
                replaced=review.replaced_by_id is not None,
                attachments=[
                    ReviewFileView(
                        id=f.id,
                        original_filename=f.original_filename,
                        filename=download_name(f, version_number),
                    )
                    for f in files
                ],
            )
        )
    return out
