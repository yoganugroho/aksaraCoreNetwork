"""
Decisions, for the handling editor and the editor-in-chief (SPEC-decisions
R1, R2; task D2). Staff who are authors of the manuscript get 404.

    GET  /manuscripts/{id}/decision-context   everything the decision needs (R2)
    POST /manuscripts/{id}/recommendations    handling editor: {type, note} (R1)
    POST /manuscripts/{id}/decisions          start the one draft (R3)
    PUT  /manuscripts/{id}/decisions/{did}    edit it
    GET  /manuscripts/{id}/decisions/{did}/preview       as the author will get it
    POST /manuscripts/{id}/decisions/{did}/attachments   PDF
    POST /manuscripts/{id}/decisions/{did}/ai-draft      fill the letter from the AI (D6)
    POST /manuscripts/{id}/decisions/{did}/send          freeze and send (R4)

    GET  /manuscripts/{id}/decisions          the author's view of sent letters (R6)
"""

import uuid

from fastapi import APIRouter, Depends, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser
from app.decisions import context, letter_draft, service, views
from app.decisions.letters import alias
from app.files.service import download_name, read_upload
from app.models.decision import Decision
from app.models.file import File
from app.models.manuscript import Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.user import User
from app.schemas.decisions import (
    AuthorDecisionView,
    AuthorReview,
    ContextReviewView,
    DecisionContext,
    DecisionView,
    DraftIn,
    DraftUpdate,
    DraftView,
    IncludedReview,
    PreviewView,
    RecommendationIn,
    RecommendationView,
    RoundCounts,
    VersionView,
)
from app.schemas.peer_review import ReviewFileView

router = APIRouter(tags=["decisions"])


async def _files(db: AsyncSession, files: list[File]) -> list[ReviewFileView]:
    out = []
    for f in files:
        number = (await db.get(ManuscriptVersion, f.version_id)).number
        out.append(
            ReviewFileView(
                id=f.id,
                original_filename=f.original_filename,
                filename=download_name(f, number),
            )
        )
    return out


async def _draft(db: AsyncSession, d: Decision) -> DraftView:
    return DraftView(
        id=d.id,
        type=d.type,
        status=d.status,
        included_review_ids=d.included_review_ids,
        revision_due_on=d.revision_due_on,
        letter_text=d.letter_text,
        attachments=await _files(db, await service.attachments(db, d)),
    )


def _recommendation(d: Decision, by: User | None) -> RecommendationView:
    return RecommendationView(
        id=d.id,
        type=d.type,
        note=d.letter_text or "",
        recommended_by=by.full_name if by else None,
        recommended_at=d.sent_at,
    )


@router.get(
    "/manuscripts/{manuscript_id}/decision-context", response_model=DecisionContext
)
async def decision_context(
    manuscript_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> DecisionContext:
    c = await context.decision_context(db, manuscript_id, user)
    numbers = {v.version.id: v.version.number for v in c.versions}
    draft = await service.open_draft(db, manuscript_id)
    return DecisionContext(
        draft=await _draft(db, draft) if draft else None,
        ai_draft_offered=await letter_draft.offered(
            db, await db.get(Manuscript, manuscript_id)
        ),
        reviews=[
            ContextReviewView(
                review_id=r.review.id,
                version_number=r.version_number,
                assignment_id=r.assignment.id,
                round_number=r.round_number,
                alias=f"Reviewer {r.alias}" if r.alias else None,
                reviewer_name=r.reviewer.full_name,
                reviewer_email=r.reviewer.email,
                status=r.assignment.status,
                recommendation=r.review.recommendation,
                comments_to_author=r.review.comments_to_author,
                confidential_comments=r.review.confidential_comments,
                answers=r.review.answers or {},
                assistant_used=r.review.assistant_used,
                submitted_at=r.review.submitted_at,
                attachments=[
                    ReviewFileView(
                        id=f.id,
                        original_filename=f.original_filename,
                        filename=download_name(f, r.version_number),
                    )
                    for f in r.attachments
                ],
            )
            for r in c.reviews
        ],
        recommendation_counts=[
            RoundCounts(round_number=n, counts=counts)
            for n, counts in c.recommendation_counts
        ],
        decisions=[
            DecisionView(
                id=d.id,
                type=d.type,
                version_number=numbers.get(d.version_id, 0),
                letter_text=d.letter_text,
                included_review_ids=d.included_review_ids,
                revision_due_on=d.revision_due_on,
                sent_by=by.full_name if by else None,
                sent_at=d.sent_at,
            )
            for d, by in c.decisions
        ],
        recommendations=[_recommendation(d, by) for d, by in c.recommendations],
        versions=[
            VersionView(
                number=v.version.number,
                submitted_at=v.version.submitted_at,
                response_to_reviewers=v.response_to_reviewers,
                response_files=[
                    ReviewFileView(
                        id=f.id,
                        original_filename=f.original_filename,
                        filename=download_name(f, v.version.number),
                    )
                    for f in v.response_files
                ],
            )
            for v in c.versions
        ],
    )


@router.post(
    "/manuscripts/{manuscript_id}/recommendations",
    response_model=RecommendationView,
    status_code=status.HTTP_201_CREATED,
)
async def recommend(
    manuscript_id: uuid.UUID,
    body: RecommendationIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> RecommendationView:
    rec = await service.recommend(db, manuscript_id, user, body.type, body.note)
    return _recommendation(rec, user)


# ── Drafts (R3) ─────────────────────────────────────────────────────────────


@router.post(
    "/manuscripts/{manuscript_id}/decisions",
    response_model=DraftView,
    status_code=status.HTTP_201_CREATED,
)
async def create_draft(
    manuscript_id: uuid.UUID,
    body: DraftIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> DraftView:
    d = await service.create_draft(
        db, manuscript_id, user, body.model_dump(exclude_unset=True)
    )
    return await _draft(db, d)


@router.put(
    "/manuscripts/{manuscript_id}/decisions/{decision_id}", response_model=DraftView
)
async def update_draft(
    manuscript_id: uuid.UUID,
    decision_id: uuid.UUID,
    body: DraftUpdate,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> DraftView:
    d = await service.update_draft(
        db, manuscript_id, decision_id, user, body.model_dump(exclude_unset=True)
    )
    return await _draft(db, d)


@router.get(
    "/manuscripts/{manuscript_id}/decisions/{decision_id}/preview",
    response_model=PreviewView,
)
async def preview(
    manuscript_id: uuid.UUID,
    decision_id: uuid.UUID,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> PreviewView:
    d, subject, included, files = await service.preview(
        db, manuscript_id, decision_id, user
    )
    return PreviewView(
        subject=subject,
        letter_text=d.letter_text or "",
        revision_due_on=d.revision_due_on,
        reviews=[IncludedReview(review_id=rid, alias=alias(n)) for rid, n in included],
        attachments=await _files(db, files),
    )


@router.post(
    "/manuscripts/{manuscript_id}/decisions/{decision_id}/attachments",
    response_model=ReviewFileView,
    status_code=status.HTTP_201_CREATED,
)
async def add_attachment(
    manuscript_id: uuid.UUID,
    decision_id: uuid.UUID,
    file: UploadFile,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ReviewFileView:
    f = await service.add_attachment(
        db,
        manuscript_id,
        decision_id,
        user,
        data=await read_upload(file),
        filename=file.filename or "decision.pdf",
    )
    [view] = await _files(db, [f])
    return view


@router.post(
    "/manuscripts/{manuscript_id}/decisions/{decision_id}/send",
    response_model=DraftView,
)
async def send(
    manuscript_id: uuid.UUID,
    decision_id: uuid.UUID,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> DraftView:
    d = await service.send(db, manuscript_id, decision_id, user)
    return await _draft(db, d)


@router.post(
    "/manuscripts/{manuscript_id}/decisions/{decision_id}/ai-draft",
    response_model=DraftView,
)
async def ai_draft(
    manuscript_id: uuid.UUID,
    decision_id: uuid.UUID,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> DraftView:
    d = await letter_draft.draft(db, manuscript_id, decision_id, user)
    return await _draft(db, d)


@router.get(
    "/manuscripts/{manuscript_id}/decisions", response_model=list[AuthorDecisionView]
)
async def author_decisions(
    manuscript_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> list[AuthorDecisionView]:
    return [
        AuthorDecisionView(
            id=a.decision.id,
            type=a.decision.type,
            version_number=a.version_number,
            letter_text=a.decision.letter_text,
            revision_due_on=a.decision.revision_due_on,
            sent_at=a.decision.sent_at,
            reviews=[
                AuthorReview(alias=alias(n), comments_to_author=text)
                for n, text in a.reviews
            ],
            attachments=await _files(db, a.attachments),
        )
        for a in await views.author_decisions(db, manuscript_id, user)
    ]
