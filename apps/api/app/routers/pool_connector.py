"""
The reviewer pool routes (SPEC-pool-connector; tag `pool-connector`). Every
route goes on `router`, which carries the flag check: with
`feature_reviewer_pool` off, each one is 404 (criterion 1).

    GET    /admin/pool/settings            ARN's address (super admin)
    PUT    /admin/pool/settings            set it; it holds no key
    GET    /journals/{journal_id}/pool       the journal's connection (manager)
    PUT    /journals/{journal_id}/pool       store its ARN key and webhook secret
    POST   /journals/{journal_id}/pool/test  ARN's ping with that key
    DELETE /journals/{journal_id}/pool       disconnect; past jobs stay read-only
    POST   /manuscripts/{manuscript_id}/rounds/{number}/pool-jobs
                                             post a job to ARN (handling editor, EIC)
    GET    /manuscripts/{manuscript_id}/rounds/{number}/pool-jobs/{job_id}/applicants
                                             ARN's applicants, screened (criterion 3)
    POST   /manuscripts/{manuscript_id}/rounds/{number}/pool-jobs/{job_id}/invite
                                             ask ARN to invite a pool reviewer
    POST   /manuscripts/{manuscript_id}/rounds/{number}/pool-jobs/{job_id}/confirm
                                             confirm one applicant; awaits funding
                                             (or the reviewer's acceptance, if free)
    GET    /manuscripts/{manuscript_id}/rounds/{number}/pool-jobs
                                             the round's jobs (pay link: manager, EIC)
    POST   /review-assignments/{assignment_id}/pool/approve    approve for payment
    POST   /review-assignments/{assignment_id}/pool/revision   ask for one revision
    POST   /review-assignments/{assignment_id}/pool/reject     reject the replacement
    GET    /journals/{journal_id}/pool/search  ARN's reviewers by topic (editors)
    GET    /journals/{journal_id}/pool/fields  the job form: ARN's fields and suggested
                                             fees, free jobs allowed, the journal's
                                             languages (editors)
    POST   /pool/webhooks/{journal_id}       ARN's signed events (no user; the
                                             signature is the check)

A key or secret is never returned, only the key's last four characters.
"""

import json
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import (
    CurrentUser,
    JournalAccess,
    require_journal_role,
    require_platform_role,
)
from app.core.secrets import decrypt_secret
from app.demo.guards import demo_protected
from app.models.journal_membership import RoleEnum
from app.models.pool import ConnectionStatus, JournalPoolConnection
from app.models.user import User
from app.pool_connector import approval, connections, funding, jobs, webhooks
from app.pool_connector.client import ArnError
from app.pool_connector.flag import require_pool
from app.pool_connector.schemas_listing import (
    FLOOR_CENTS,
    LANGUAGE_PATTERN,
    Keyword,
    fee_matches_free,
    unique_keywords,
)

router = APIRouter(tags=["pool-connector"], dependencies=[Depends(require_pool)])

SuperAdmin = Annotated[User, Depends(require_platform_role(RoleEnum.SUPER_ADMIN))]
Manager = Annotated[
    JournalAccess, Depends(require_journal_role(RoleEnum.JOURNAL_MANAGER))
]


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    arn_base_url: str = Field(min_length=1, max_length=500)


class SettingsRead(BaseModel):
    arn_base_url: str | None


class ConnectBody(BaseModel):
    """ARN's `arnk_…` key and `whsec_…` webhook secret for this journal."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=12, max_length=200, pattern=r"^arnk_\S+$")
    webhook_secret: str = Field(min_length=12, max_length=200, pattern=r"^whsec_\S+$")


class ConnectionRead(BaseModel):
    connected: bool
    key_last4: str | None
    last_success_at: datetime | None
    connected_at: datetime | None


def _read(connection: JournalPoolConnection | None) -> ConnectionRead:
    return ConnectionRead(**connections.view(connection).__dict__)


def _demo_locked() -> None:
    """On a public demo the ARN connection comes from DEMO_ARN_* (the seed
    writes it): visitors, all of them admins, can't point it elsewhere."""
    if settings.feature_demo_mode:
        raise demo_protected("The reviewer pool connection can't change in the demo.")


def _arn_failed(exc: ArnError) -> HTTPException:
    """ARN's answer, for the manager: a refused key is theirs to fix."""
    refused = exc.code in ("unauthorized", "key_revoked")
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT
        if exc.code in ("not_configured", "not_connected")
        else status.HTTP_502_BAD_GATEWAY,
        detail={
            "code": exc.code,
            "message": "Aksara Review refused this key. Copy it again from the journal's "
            "account on Aksara Review, or issue a new one there."
            if refused
            else exc.message,
        },
    )


@router.get("/admin/pool/settings", response_model=SettingsRead)
async def get_settings(
    user: SuperAdmin, db: AsyncSession = Depends(get_db)
) -> SettingsRead:
    return SettingsRead(arn_base_url=await connections.base_url(db))


@router.put("/admin/pool/settings", response_model=SettingsRead)
async def put_settings(
    body: SettingsBody, user: SuperAdmin, db: AsyncSession = Depends(get_db)
) -> SettingsRead:
    _demo_locked()
    try:
        url = await connections.set_base_url(db, body.arn_base_url)
    except connections.BadBaseURLError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    await db.commit()
    return SettingsRead(arn_base_url=url)


@router.get("/journals/{journal_id}/pool", response_model=ConnectionRead)
async def get_connection(
    access: Manager, db: AsyncSession = Depends(get_db)
) -> ConnectionRead:
    return _read(await db.get(JournalPoolConnection, access.journal.id))


@router.put("/journals/{journal_id}/pool", response_model=ConnectionRead)
async def put_connection(
    body: ConnectBody, access: Manager, db: AsyncSession = Depends(get_db)
) -> ConnectionRead:
    _demo_locked()
    connection = await connections.connect(
        db,
        access.journal.id,
        key=body.key,
        webhook_secret=body.webhook_secret,
        user_id=access.user.id,
    )
    await db.commit()
    return _read(connection)


@router.post("/journals/{journal_id}/pool/test")
async def test_connection(access: Manager, db: AsyncSession = Depends(get_db)) -> dict:
    try:
        answer = await connections.test(db, access.journal.id)
    except ArnError as exc:
        raise _arn_failed(exc) from exc
    await db.commit()
    return {
        "ok": True,
        "journal_name": answer.get("journal_name"),
        "journal_country": answer.get("journal_country"),
    }


@router.delete("/journals/{journal_id}/pool", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(
    access: Manager, db: AsyncSession = Depends(get_db)
) -> Response:
    _demo_locked()
    await connections.disconnect(db, access.journal.id)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class PostJobIn(BaseModel):
    """What the editor chooses (R2). Keywords are typed or picked by the
    editor, never copied from the submission. A free job has no fee."""

    model_config = ConfigDict(extra="forbid")

    field: str = Field(pattern=r"^[a-z_]+$", max_length=40)
    keywords: list[Keyword] = Field(min_length=1, max_length=5)
    # The manuscript's language
    language: str = Field(pattern=LANGUAGE_PATTERN, max_length=35)
    free: bool = False
    fee_cents: int | None = Field(default=None, ge=FLOOR_CENTS)
    deadline_days: int = Field(ge=1, le=365)

    _unique = field_validator("keywords")(lambda cls, v: unique_keywords(v))

    @model_validator(mode="after")
    def _fee(self):
        fee_matches_free(self.free, self.fee_cents)
        return self


class PoolJobView(BaseModel):
    id: uuid.UUID
    round_id: uuid.UUID
    field: str
    keywords: list[str]
    country: str
    language: str | None
    free: bool
    fee_cents: int | None
    deadline_days: int
    status: str
    created_at: datetime
    confirmed_name: str | None = None
    confirmed_orcid: str | None = None
    funding_deadline: datetime | None = None
    acceptance_deadline: datetime | None = None
    # "Pay on ARN", for the journal manager and the EIC only (R4)
    pay_url: str | None = None


def _job_view(job, *, payer: bool) -> PoolJobView:
    view = PoolJobView.model_validate(job, from_attributes=True)
    if not payer:
        view.pay_url = None
    return view


@router.post(
    "/manuscripts/{manuscript_id}/rounds/{number}/pool-jobs",
    response_model=PoolJobView,
    status_code=status.HTTP_201_CREATED,
)
async def post_job(
    manuscript_id: uuid.UUID,
    number: int,
    body: PostJobIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> PoolJobView:
    job = await jobs.post_job(
        db,
        manuscript_id,
        number,
        user,
        field=body.field,
        keywords=body.keywords,
        language=body.language,
        free=body.free,
        fee_cents=body.fee_cents,
        deadline_days=body.deadline_days,
    )
    await db.commit()
    await db.refresh(job)
    return _job_view(job, payer=await jobs.sees_pay_link(db, manuscript_id, user))


@router.post("/pool/webhooks/{journal_id}")
async def webhook(
    journal_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db)
) -> dict:
    """One ARN event for the journal (R6). The same 401 for an unknown or
    disconnected journal, another journal's secret, a bad signature or an old
    timestamp, and nothing changes."""
    body = await request.body()
    refused = HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad signature.")
    connection = await db.get(JournalPoolConnection, journal_id)
    if connection is None or connection.status != ConnectionStatus.CONNECTED.value:
        raise refused
    if not webhooks.verify(
        decrypt_secret(connection.webhook_secret_encrypted),
        request.headers.get("ARN-Timestamp"),
        body,
        request.headers.get("ARN-Signature"),
        now=webhooks.now(),
    ):
        raise refused
    try:
        event = json.loads(body)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Not JSON.") from exc
    if not isinstance(event, dict) or event.get("id") != request.headers.get(
        "ARN-Event-Id"
    ):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Event id mismatch.")
    return {"handled": await webhooks.handle(db, journal_id, event)}


Editor = Annotated[
    JournalAccess,
    Depends(require_journal_role(RoleEnum.EDITOR_IN_CHIEF, RoleEnum.ASSOCIATE_EDITOR)),
]


class InviteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer_id: uuid.UUID


def _job_path(suffix: str) -> str:
    return "/manuscripts/{manuscript_id}/rounds/{number}/pool-jobs/{job_id}" + suffix


@router.get(_job_path("/applicants"))
async def list_applicants(
    manuscript_id: uuid.UUID,
    number: int,
    job_id: uuid.UUID,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """ARN's applicants as ARN returns them, each with `blocked` (why they
    can't be confirmed: an author) and `warnings`."""
    found = await jobs.applicants(db, manuscript_id, number, job_id, user)
    await db.commit()
    return {"applicants": found}


@router.post(_job_path("/invite"), status_code=status.HTTP_202_ACCEPTED)
async def invite_reviewer(
    manuscript_id: uuid.UUID,
    number: int,
    job_id: uuid.UUID,
    body: InviteBody,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> Response:
    await jobs.invite(
        db, manuscript_id, number, job_id, user, reviewer_id=body.reviewer_id
    )
    await db.commit()
    return Response(status_code=status.HTTP_202_ACCEPTED)


@router.get("/journals/{journal_id}/pool/search")
async def search_reviewers(
    access: Editor,
    topic: Annotated[str, Query(min_length=2, max_length=200)],
    field: Annotated[str | None, Query(pattern=r"^[a-z_]+$", max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=12)] = None,
    db: AsyncSession = Depends(get_db),
) -> dict:
    found = await jobs.search(
        db, access.journal.id, topic=topic, field=field, limit=limit, cursor=cursor
    )
    await db.commit()
    return found


@router.get("/journals/{journal_id}/pool/fields")
async def list_fields(access: Editor, db: AsyncSession = Depends(get_db)) -> dict:
    found = await jobs.fields(db, access.journal.id)
    await db.commit()
    return found


class ConfirmBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer_id: uuid.UUID
    # The authors' excluded list warned and the editor goes ahead (R3)
    confirm: bool = False


@router.post(_job_path("/confirm"), response_model=PoolJobView)
async def confirm_applicant(
    manuscript_id: uuid.UUID,
    number: int,
    job_id: uuid.UUID,
    body: ConfirmBody,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> PoolJobView:
    job = await funding.confirm(
        db,
        manuscript_id,
        number,
        job_id,
        user,
        reviewer_id=body.reviewer_id,
        confirm_warnings=body.confirm,
    )
    await db.commit()
    await db.refresh(job)
    return _job_view(job, payer=await jobs.sees_pay_link(db, manuscript_id, user))


@router.get(
    "/manuscripts/{manuscript_id}/rounds/{number}/pool-jobs",
    response_model=list[PoolJobView],
)
async def list_round_jobs(
    manuscript_id: uuid.UUID,
    number: int,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> list[PoolJobView]:
    found, payer = await jobs.round_jobs(db, manuscript_id, number, user)
    return [_job_view(job, payer=payer) for job in found]


class ApproveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: StrictInt | None = Field(default=None, ge=1, le=5)


class ReasonBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=2000)


class PoolActionView(BaseModel):
    pool_job_id: uuid.UUID
    status: str


@router.post(
    "/review-assignments/{assignment_id}/pool/approve", response_model=PoolActionView
)
async def approve_review(
    assignment_id: uuid.UUID,
    body: ApproveBody,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> PoolActionView:
    job = await approval.approve(db, assignment_id, user, rating=body.rating)
    return PoolActionView(pool_job_id=job.id, status=job.status)


@router.post(
    "/review-assignments/{assignment_id}/pool/revision", response_model=PoolActionView
)
async def ask_for_revision(
    assignment_id: uuid.UUID,
    body: ReasonBody,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> PoolActionView:
    job = await approval.request_revision(db, assignment_id, user, reason=body.reason)
    return PoolActionView(pool_job_id=job.id, status=job.status)


@router.post(
    "/review-assignments/{assignment_id}/pool/reject", response_model=PoolActionView
)
async def reject_review(
    assignment_id: uuid.UUID,
    body: ReasonBody,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> PoolActionView:
    job = await approval.reject(db, assignment_id, user, reason=body.reason)
    return PoolActionView(pool_job_id=job.id, status=job.status)
