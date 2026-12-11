"""
What invitees and reviewers reach (SPEC-peer-review R2, R4). Every route here
carries the `reviewer` tag and answers with a schema from
`app.peer_review.schemas_reviewer`; the anonymity suite (task P6) checks both.

    POST /review-invitations/peek       the invitation, by its emailed token
    POST /review-invitations/accept     signed in, verified email
    POST /review-invitations/register   create the account with the invited address, and accept
    POST /review-invitations/decline
    GET  /reviews/assignments                 my accepted reviews
    GET  /reviews/assignments/{id}            the portal: the paper, the review copy, my review
    PUT  /reviews/assignments/{id}/review     autosave
    POST /reviews/assignments/{id}/attachments   PDF
    POST /reviews/assignments/{id}/submit     freezes it
    POST /reviews/assignments/{id}/assistant  start the review assistant
    GET  /reviews/assignments/{id}/assistant  its latest run and draft comments
    PUT  /reviews/assignments/{id}/assistant/comments/{comment_id}   keep, edit or discard
The token travels in the body, not the path, so it stays out of access logs.
"""

import uuid

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser, get_redis, require_verified_email
from app.files.service import download_name, read_upload
from app.models.user import User
from app.peer_review import assistant, invitations, reviews
from app.peer_review.catalog import QUESTIONS, RECOMMENDATIONS
from app.peer_review.schemas_reviewer import (
    AcceptedView,
    AssignmentRow,
    AssistantChoiceIn,
    AssistantComment,
    AssistantView,
    DeclineInvitationIn,
    FormQuestion,
    FormRecommendation,
    InvitationTokenIn,
    InviteeView,
    PortalView,
    RegisterAndAcceptIn,
    ReviewDraft,
    ReviewerFile,
    ReviewIn,
)
from app.services.action_tokens import TokenInvalid
from app.services.auth_service import AuthService
from app.submissions.service import problem

router = APIRouter(tags=["reviewer"])


def _invalid_link() -> HTTPException:
    return problem(
        400,
        "invalid-or-expired-link",
        "Invalid Link",
        "This link is invalid or has expired",
    )


def _accepted(a, alias: int) -> AcceptedView:
    return AcceptedView(alias=f"Reviewer {alias}", due_at=a.due_at.isoformat())


@router.post("/review-invitations/peek", response_model=InviteeView)
async def peek_invitation(
    body: InvitationTokenIn, db: AsyncSession = Depends(get_db)
) -> InviteeView:
    try:
        return InviteeView(**await invitations.peek(db, body.token))
    except TokenInvalid:
        raise _invalid_link() from None


@router.post("/review-invitations/accept", response_model=AcceptedView)
async def accept_invitation(
    body: InvitationTokenIn,
    user: User = Depends(require_verified_email),
    db: AsyncSession = Depends(get_db),
) -> AcceptedView:
    try:
        a, alias = await invitations.accept(db, body.token, user)
    except TokenInvalid:
        await db.rollback()
        raise _invalid_link() from None
    except HTTPException:
        await db.rollback()
        raise
    return _accepted(a, alias)


@router.post(
    "/review-invitations/register",
    response_model=AcceptedView,
    status_code=status.HTTP_201_CREATED,
)
async def register_and_accept(
    body: RegisterAndAcceptIn,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> AcceptedView:
    """The invited address, proven by the link, gets a verified account
    (decision 2); then sign in with it as usual."""
    try:
        email = await invitations.invited_email(db, body.token)
        user = await AuthService(db, redis).create_verified(body.registration(email))
        a, alias = await invitations.accept(db, body.token, user)
    except TokenInvalid:
        await db.rollback()
        raise _invalid_link() from None
    except HTTPException:
        await db.rollback()
        raise
    return _accepted(a, alias)


@router.post("/review-invitations/decline", status_code=status.HTTP_204_NO_CONTENT)
async def decline_invitation(
    body: DeclineInvitationIn, db: AsyncSession = Depends(get_db)
) -> Response:
    try:
        await invitations.decline(db, body.token, body.reason, body.suggested_alternate)
    except TokenInvalid:
        await db.rollback()
        raise _invalid_link() from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── The portal (R4, R5) ─────────────────────────────────────────────────────


def _file(f, version_number: int) -> ReviewerFile:
    return ReviewerFile(
        id=str(f.id),
        filename=download_name(f, version_number),
        size_bytes=f.size_bytes,
        media_type=f.media_type,
    )


def _draft(r) -> ReviewDraft | None:
    if r is None:
        return None
    return ReviewDraft(
        recommendation=r.recommendation,
        comments_to_author=r.comments_to_author,
        confidential_comments=r.confidential_comments,
        answers=r.answers or {},
        submitted_at=r.submitted_at.isoformat() if r.submitted_at else None,
    )


async def _row(db: AsyncSession, p: reviews.Portal) -> dict:
    return {
        "id": str(p.assignment.id),
        "alias": f"Reviewer {p.alias}",
        "journal_name": p.settings.name,
        "title": p.texts["title"],
        "status": p.assignment.status,
        "due_at": p.assignment.due_at.isoformat() if p.assignment.due_at else None,
        "round_open": p.round.closed_at is None,
    }


async def _portal_view(db: AsyncSession, p: reviews.Portal) -> PortalView:
    from app.models.manuscript_version import ManuscriptVersion

    number = (await db.get(ManuscriptVersion, p.round.version_id)).number
    return PortalView(
        **await _row(db, p),
        abstract=p.texts["abstract"],
        keywords=p.texts["keywords"],
        review_guidelines=p.settings.review_guidelines,
        review_copy=_file(p.copy, number) if p.copy else None,
        attachments=[_file(f, number) for f in p.attachments],
        review=_draft(p.review),
        revision_reason=p.assignment.revision_reason,
        questions=[
            FormQuestion(id=q.id, text=q.text, scale=q.scale) for q in QUESTIONS
        ],
        recommendations=[
            FormRecommendation(id=r.id, name=r.name) for r in RECOMMENDATIONS
        ],
        assistant_offered=await assistant.offered(db, p.manuscript),
    )


@router.get("/reviews/assignments", response_model=list[AssignmentRow])
async def my_reviews(
    user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> list[AssignmentRow]:
    return [
        AssignmentRow(**await _row(db, p))
        for p in await reviews.my_assignments(db, user)
    ]


@router.get("/reviews/assignments/{assignment_id}", response_model=PortalView)
async def review_portal(
    assignment_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> PortalView:
    return await _portal_view(db, await reviews.portal(db, assignment_id, user))


@router.put("/reviews/assignments/{assignment_id}/review", response_model=ReviewDraft)
async def save_review(
    assignment_id: uuid.UUID,
    body: ReviewIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ReviewDraft:
    return _draft(
        await reviews.save_draft(
            db, assignment_id, user, body.model_dump(exclude_unset=True)
        )
    )


@router.post(
    "/reviews/assignments/{assignment_id}/attachments",
    response_model=ReviewerFile,
    status_code=status.HTTP_201_CREATED,
)
async def add_review_attachment(
    assignment_id: uuid.UUID,
    file: UploadFile,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ReviewerFile:
    from app.models.manuscript_version import ManuscriptVersion

    f = await reviews.add_attachment(
        db,
        assignment_id,
        user,
        data=await read_upload(file),
        filename=file.filename or "review.pdf",
    )
    return _file(f, (await db.get(ManuscriptVersion, f.version_id)).number)


@router.post("/reviews/assignments/{assignment_id}/submit", response_model=ReviewDraft)
async def submit_review(
    assignment_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> ReviewDraft:
    return _draft(await reviews.submit(db, assignment_id, user))


# ── The review assistant (SPEC-peer-review AI) ──────────────────────────────


def _comment(c) -> AssistantComment:
    return AssistantComment(
        id=str(c.id),
        agent=c.agent_name,
        kind=c.comment_type,
        section=c.section,
        content=c.content or c.comment_text or "",
        evidence_quote=c.evidence_quote,
        status=c.status,
        edited_text=c.edited_text,
    )


async def _assistant_view(db: AsyncSession, assignment_id, user) -> AssistantView:
    offered, job, comments = await assistant.view(db, assignment_id, user)
    return AssistantView(
        offered=offered,
        status=job.status.value if job else None,
        comments=[_comment(c) for c in comments],
    )


@router.post(
    "/reviews/assignments/{assignment_id}/assistant",
    response_model=AssistantView,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_review_assistant(
    assignment_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> AssistantView:
    await assistant.start(db, assignment_id, user)
    return await _assistant_view(db, assignment_id, user)


@router.get(
    "/reviews/assignments/{assignment_id}/assistant", response_model=AssistantView
)
async def review_assistant(
    assignment_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> AssistantView:
    return await _assistant_view(db, assignment_id, user)


@router.put(
    "/reviews/assignments/{assignment_id}/assistant/comments/{comment_id}",
    response_model=AssistantComment,
)
async def choose_assistant_comment(
    assignment_id: uuid.UUID,
    comment_id: uuid.UUID,
    body: AssistantChoiceIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> AssistantComment:
    return _comment(
        await assistant.choose(
            db, assignment_id, user, comment_id, body.action, body.text
        )
    )
