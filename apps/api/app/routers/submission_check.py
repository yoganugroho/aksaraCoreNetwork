"""
The AI submission check (SPEC-editorial-workflow AI section, task W5): the
handling editor or an EIC; anyone else gets 404, or 403 when they see the
manuscript but don't handle it. Flags never change the state.

    POST /manuscripts/{id}/submission-check                  queue a check (202)
    GET  /manuscripts/{id}/submission-check                  the latest one, or null
    POST /manuscripts/{id}/submission-check/{run_id}/review  keep or discard each flag
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser
from app.editorial_workflow import submission_check
from app.schemas.submission_check import (
    SubmissionCheckQueued,
    SubmissionCheckReviewIn,
    SubmissionCheckReviewOut,
    SubmissionCheckView,
)

router = APIRouter(
    prefix="/manuscripts/{manuscript_id}/submission-check", tags=["editorial-workflow"]
)
Db = Annotated[AsyncSession, Depends(get_db)]


@router.post(
    "",
    response_model=SubmissionCheckQueued,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run the AI submission check (flags for the editor)",
)
async def start(
    manuscript_id: uuid.UUID, user: CurrentUser, db: Db
) -> SubmissionCheckQueued:
    await submission_check.start(db, manuscript_id, user)
    return SubmissionCheckQueued()


@router.get("", response_model=SubmissionCheckView | None)
async def latest(manuscript_id: uuid.UUID, user: CurrentUser, db: Db):
    return await submission_check.view(db, manuscript_id, user)


@router.post("/{run_id}/review", response_model=SubmissionCheckReviewOut)
async def review(
    manuscript_id: uuid.UUID,
    run_id: uuid.UUID,
    body: SubmissionCheckReviewIn,
    user: CurrentUser,
    db: Db,
) -> SubmissionCheckReviewOut:
    disposition = await submission_check.review(
        db, manuscript_id, user, run_id, body.choices
    )
    return SubmissionCheckReviewOut(disposition=disposition.value)
