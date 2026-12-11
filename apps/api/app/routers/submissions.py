"""
Submissions routes (SPEC-submissions). Draft and submit routes are in
submission_drafts.py.

    GET  /me/submissions                          the user's journal manuscripts
    GET  /me/submissions/{id}                     author view (submitter, linked co-authors)
    GET  /journals/{journal_id}/submissions       staff; by state and date, paged
    GET  /journals/{journal_id}/submissions/{id}  staff view
    POST /manuscripts/{id}/withdraw               submitter, with a reason (R8)
    PUT  /manuscripts/{id}/response-to-reviewers  revision drafts (R8)
    GET  /ror/organizations?q=                    signed in; organisations matching q, from ROR
"""

import uuid
from datetime import date
from typing import Annotated, Any

import httpx
import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import (
    CurrentUser,
    JournalAccess,
    get_redis,
    limiter,
    require_journal_role,
)
from app.core.permissions import STAFF_ROLES
from app.files.service import download_name
from app.models.manuscript import EditorialState
from app.schemas.file import AuthorFileView, StaffFileView
from app.schemas.submission_drafts import SuggestionOut
from app.schemas.submissions import (
    AuthorSubmissionView,
    AuthorVersionView,
    ContributorChanges,
    ResponseToReviewersIn,
    StaffSubmissionView,
    StaffVersionView,
    SubmissionPage,
    SubmissionRow,
    VersionOut,
    WithdrawIn,
)
from app.submissions import revision, ror, service, views
from app.submissions.submit import display_number

router = APIRouter(tags=["submissions"])
Db = Annotated[AsyncSession, Depends(get_db)]
Staff = Annotated[JournalAccess, Depends(require_journal_role(*STAFF_ROLES))]


def _file(view, file, version_number: int):
    fields = {k: getattr(file, k) for k in view.model_fields if hasattr(file, k)}
    return view(
        **fields,
        version_number=version_number,
        filename=download_name(file, version_number),
    )


def _head(d: views.Detail) -> dict[str, Any]:
    m = d.manuscript
    return {
        "id": m.id,
        "journal_id": d.journal.id,
        "journal_name": d.journal.name,
        "number": m.number,
        "display_number": display_number(d.journal.short_name, m.number),
        "editorial_state": m.editorial_state,
        "version_number": d.versions[-1].number,
        "versions": [VersionOut.model_validate(v) for v in d.versions],
        "withdrawn_at": m.withdrawn_at,
        "updated_at": m.updated_at,
    }


def _submitted(d: views.Detail, staff: bool) -> dict[str, Any]:
    s = d.latest
    contributors = [
        {**c, "linked": c.get("user_id") is not None} for c in s["contributors"]
    ]
    out = {
        "number": d.latest_version.number,
        "submitted_at": d.latest_version.submitted_at,
        "texts": s["texts"],
        "contributors": contributors,
        "references": s["references"],
        "declarations": s["declarations"],
        "response_to_reviewers": s.get("response_to_reviewers"),
        "license": s["license"],
    }
    if staff:
        out["cover_letter"] = s.get("cover_letter")
    return out


# ── Author ──────────────────────────────────────────────────────────────────


@router.get("/me/submissions", response_model=list[SubmissionRow])
async def my_submissions(user: CurrentUser, db: Db) -> list[dict]:
    return await views.my_submissions(db, user)


@router.get("/me/submissions/{manuscript_id}", response_model=AuthorSubmissionView)
async def my_submission(
    manuscript_id: uuid.UUID, user: CurrentUser, db: Db
) -> AuthorSubmissionView:
    d = await views.author_detail(db, manuscript_id, user)
    return AuthorSubmissionView(
        **_head(d),
        submitted=(
            AuthorVersionView.model_validate(_submitted(d, staff=False))
            if d.latest
            else None
        ),
        files=[_file(AuthorFileView, f, n) for f, n in d.files],
    )


@router.post("/manuscripts/{manuscript_id}/withdraw", response_model=SubmissionRow)
async def withdraw(
    manuscript_id: uuid.UUID, body: WithdrawIn, user: CurrentUser, db: Db
) -> dict:
    m = await revision.withdraw(db, manuscript_id, user, body.reason)
    (row,) = await views.rows_for(db, [m.id])
    return row


@router.put(
    "/manuscripts/{manuscript_id}/response-to-reviewers",
    response_model=ResponseToReviewersIn,
)
async def put_response_to_reviewers(
    manuscript_id: uuid.UUID, body: ResponseToReviewersIn, user: CurrentUser, db: Db
) -> ResponseToReviewersIn:
    text = await revision.put_response_to_reviewers(
        db, manuscript_id, user, body.response_to_reviewers
    )
    return ResponseToReviewersIn(response_to_reviewers=text)


# ── Staff ───────────────────────────────────────────────────────────────────


@router.get("/journals/{journal_id}/submissions", response_model=SubmissionPage)
async def journal_submissions(
    access: Staff,
    db: Db,
    state: EditorialState | None = None,
    submitted_from: date | None = None,
    submitted_to: date | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> SubmissionPage:
    items, total = await views.journal_submissions(
        db,
        access,
        state=state,
        submitted_from=submitted_from,
        submitted_to=submitted_to,
        page=page,
        page_size=page_size,
    )
    return SubmissionPage(items=items, total=total, page=page, page_size=page_size)


@router.get(
    "/journals/{journal_id}/submissions/{manuscript_id}",
    response_model=StaffSubmissionView,
)
async def journal_submission(
    manuscript_id: uuid.UUID, access: Staff, db: Db
) -> StaffSubmissionView:
    d = await views.staff_detail(db, access, manuscript_id)
    changes = (
        ContributorChanges(**views.contributor_changes(d.previous, d.latest))
        if d.previous
        else None
    )
    return StaffSubmissionView(
        **_head(d),
        submitted=StaffVersionView.model_validate(_submitted(d, staff=True)),
        withdrawal_reason=d.manuscript.withdrawal_reason,
        reviewer_suggestions=[
            SuggestionOut.model_validate(s)
            for s in await service.list_suggestions(db, d.manuscript.id)
        ],
        contributor_changes=changes,
        files=[_file(StaffFileView, f, n) for f, n in d.files],
    )


# ── ROR lookup (decision 3) ─────────────────────────────────────────────────


class RorOrganization(BaseModel):
    id: str
    name: str
    country: str | None


def ror_transport() -> httpx.AsyncBaseTransport | None:
    """None: the real network. Tests override this with a fake transport."""
    return None


ror_router = APIRouter(prefix="/ror", tags=["submissions"])


@ror_router.get(
    "/organizations",
    response_model=list[RorOrganization],
    summary="Look up research organisations in ROR",
)
@limiter.limit("60/minute")
async def ror_organizations(
    request: Request,
    current_user: CurrentUser,
    q: str = Query(..., max_length=200),
    redis: aioredis.Redis = Depends(get_redis),
    transport: httpx.AsyncBaseTransport | None = Depends(ror_transport),
) -> list[dict]:
    return await ror.search(q, redis, transport=transport)
