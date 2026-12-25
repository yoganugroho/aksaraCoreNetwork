"""
Submission drafts (SPEC-submissions R1–R6, task S4). Each wizard step saves
through its own endpoint. Only the submitter reaches a draft; anyone else
gets 404. Signing in is enough: a verified email is needed only to submit.

    POST   /journals/{journal_id}/manuscripts         start a draft
    POST   /submissions/drafts                        start one from the journal's short name
    GET    /manuscripts/{id}/draft                    everything entered so far
    DELETE /manuscripts/{id}                          a never-submitted draft
    PUT    /manuscripts/{id}/texts/{language}         title, abstract, keywords
    DELETE /manuscripts/{id}/texts/{language}
    PUT    /manuscripts/{id}/references
    PUT    /manuscripts/{id}/cover-letter
    PUT    /manuscripts/{id}/contributors             the whole ordered list
    PUT    /manuscripts/{id}/declarations
    PUT    /manuscripts/{id}/reviewer-suggestions     journal toggle
    POST   /manuscripts/{id}/consent                  when the journal asks
    POST   /manuscripts/{id}/files                    stage, component, file
    DELETE /manuscripts/{id}/files/{file_id}
    POST   /manuscripts/{id}/submit               verified email (R7)
    POST   /manuscripts/{id}/extract              AI: fill in from my file
    GET    /manuscripts/{id}/suggestions          the latest run's suggestions
    POST   /manuscripts/{id}/suggestions/{run_id}/review
    POST   /manuscripts/{id}/coauthors/{contributor_id}/resend   (R5)
    POST   /manuscripts/{id}/coauthors/cancel
    POST   /coauthor-confirmations/peek|confirm|decline   the emailed token, in the body
"""

import uuid

import redis.asyncio as aioredis
from fastapi import (
    APIRouter,
    Cookie,
    Depends,
    Form,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import (
    CurrentUser,
    get_current_user,
    get_redis,
    require_verified_email,
)
from app.core.errors import problem
from app.files.service import download_name, read_upload
from app.models.file import FileComponent, FileStage
from app.models.manuscript_text import ManuscriptText
from app.models.user import User
from app.schemas.file import AuthorFileView
from app.schemas.submission_drafts import (
    CoauthorRequestView,
    ConfirmOut,
    ConsentOut,
    ContributorOut,
    ContributorsIn,
    CoverLetterIn,
    DeclarationsIn,
    DeclineIn,
    DraftJournal,
    DraftLicense,
    DraftView,
    ExtractionOut,
    ReferencesIn,
    ReviewSuggestionsIn,
    ReviewSuggestionsOut,
    StartDraftIn,
    SubmitIn,
    SubmitOut,
    SuggestionOut,
    SuggestionsIn,
    SuggestionsView,
    TextIn,
    TextOut,
    TokenIn,
)
from app.services.action_tokens import TokenInvalid
from app.submissions import coauthors, service, suggestions
from app.submissions.submit import display_number, submit

router = APIRouter(tags=["submissions"])


def _file_view(file, version_number: int) -> AuthorFileView:
    fields = {
        k: getattr(file, k) for k in AuthorFileView.model_fields if hasattr(file, k)
    }
    return AuthorFileView(
        **fields,
        version_number=version_number,
        filename=download_name(file, version_number),
    )


async def _journal(db: AsyncSession, journal_id: uuid.UUID) -> DraftJournal:
    from app.core.config import settings as app_settings
    from app.journal_setup.catalog import LICENSES
    from app.journal_setup.service import ai_policy_summary, get_journal_settings

    j = await get_journal_settings(db, journal_id)
    policy = j.ai_policy
    lic = next((x for x in LICENSES if x.id == j.default_license), None)
    return DraftJournal(
        id=j.journal_id,
        name=j.name,
        short_name=j.short_name,
        primary_language=j.primary_language,
        other_languages=list(j.other_languages),
        blind_mode=j.blind_mode.value,
        license=DraftLicense(id=lic.id, name=lic.name, url=lic.url) if lic else None,
        allow_suggested_reviewers=j.allow_suggested_reviewers,
        require_coauthor_confirmation=j.require_coauthor_confirmation,
        author_disclosure_required=policy.author_disclosure_required,
        author_consent_required=policy.author_consent_required,
        extraction_allowed=app_settings.feature_ai_reviewer
        and policy.ai_enabled
        and "METADATA_EXTRACTION" in policy.allowed_assistants,
        translation_allowed=app_settings.feature_ai_reviewer
        and policy.ai_enabled
        and "ABSTRACT_TRANSLATION" in policy.allowed_assistants
        and bool(j.other_languages),
        ai_policy=ai_policy_summary(policy),
    )


async def _draft_view(db: AsyncSession, m) -> DraftView:
    version = await service.current_version(db, m)
    texts = await db.execute(
        select(ManuscriptText)
        .where(ManuscriptText.manuscript_id == m.id)
        .order_by(ManuscriptText.language)
    )
    files = await service.list_draft_files(db, m, version)
    return DraftView(
        id=m.id,
        journal_id=m.journal_id,
        journal=await _journal(db, m.journal_id),
        editorial_state=m.editorial_state,
        version_number=version.number,
        texts=[TextOut.model_validate(t) for t in texts.scalars()],
        reference_list=m.reference_list or [],
        cover_letter=m.cover_letter,
        response_to_reviewers=m.response_to_reviewers,
        contributors=[
            ContributorOut.of(c) for c in await service.list_contributors(db, m.id)
        ],
        declarations=m.declarations or {},
        ai_consent_at=m.ai_consent_at,
        reviewer_suggestions=[
            SuggestionOut.model_validate(s)
            for s in await service.list_suggestions(db, m.id)
        ],
        files=[_file_view(f, version.number) for f in files],
        waiting_for_coauthors=await coauthors.is_waiting(db, m.id),
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


@router.post(
    "/journals/{journal_id}/manuscripts",
    response_model=DraftView,
    status_code=status.HTTP_201_CREATED,
    summary="Start a submission draft",
)
async def create_draft(
    journal_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> DraftView:
    m = await service.create_draft(db, journal_id, user)
    return await _draft_view(db, m)


@router.post(
    "/submissions/drafts",
    response_model=DraftView,
    status_code=status.HTTP_201_CREATED,
    summary="Start a submission draft from the journal's short name",
)
async def create_draft_by_short_name(
    body: StartDraftIn, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> DraftView:
    m = await service.create_draft_by_short_name(db, body.short_name, user)
    return await _draft_view(db, m)


@router.get("/manuscripts/{manuscript_id}/draft", response_model=DraftView)
async def get_draft(
    manuscript_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> DraftView:
    return await _draft_view(db, await service.own_manuscript(db, manuscript_id, user))


@router.delete("/manuscripts/{manuscript_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_draft(
    manuscript_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> Response:
    await service.delete_draft(db, manuscript_id, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/manuscripts/{manuscript_id}/texts/{language}", response_model=TextOut)
async def put_text(
    manuscript_id: uuid.UUID,
    language: str,
    body: TextIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> TextOut:
    row = await service.put_text(db, manuscript_id, user, language, **body.model_dump())
    return TextOut.model_validate(row)


@router.delete(
    "/manuscripts/{manuscript_id}/texts/{language}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_text(
    manuscript_id: uuid.UUID,
    language: str,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> Response:
    await service.delete_text(db, manuscript_id, user, language)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/manuscripts/{manuscript_id}/references", response_model=ReferencesIn)
async def put_references(
    manuscript_id: uuid.UUID,
    body: ReferencesIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ReferencesIn:
    refs = await service.put_references(db, manuscript_id, user, body.references)
    return ReferencesIn(references=refs)


@router.put("/manuscripts/{manuscript_id}/cover-letter", response_model=CoverLetterIn)
async def put_cover_letter(
    manuscript_id: uuid.UUID,
    body: CoverLetterIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> CoverLetterIn:
    text = await service.put_cover_letter(db, manuscript_id, user, body.cover_letter)
    return CoverLetterIn(cover_letter=text)


@router.put(
    "/manuscripts/{manuscript_id}/contributors", response_model=list[ContributorOut]
)
async def put_contributors(
    manuscript_id: uuid.UUID,
    body: ContributorsIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> list[ContributorOut]:
    rows = await service.put_contributors(
        db,
        manuscript_id,
        user,
        [
            {**c.model_dump(exclude={"orcid_ref"}), "orcid_id": c.orcid_ref}
            for c in body.contributors
        ],
    )
    return [ContributorOut.of(c) for c in rows]


@router.put("/manuscripts/{manuscript_id}/declarations", response_model=DeclarationsIn)
async def put_declarations(
    manuscript_id: uuid.UUID,
    body: DeclarationsIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> DeclarationsIn:
    values = await service.put_declarations(db, manuscript_id, user, body.declarations)
    return DeclarationsIn(declarations=values)


@router.put(
    "/manuscripts/{manuscript_id}/reviewer-suggestions",
    response_model=list[SuggestionOut],
)
async def put_reviewer_suggestions(
    manuscript_id: uuid.UUID,
    body: SuggestionsIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> list[SuggestionOut]:
    rows = await service.put_reviewer_suggestions(
        db, manuscript_id, user, [s.model_dump() for s in body.reviewer_suggestions]
    )
    return [SuggestionOut.model_validate(s) for s in rows]


@router.post("/manuscripts/{manuscript_id}/consent", response_model=ConsentOut)
async def give_consent(
    manuscript_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> ConsentOut:
    return ConsentOut(ai_consent_at=await service.give_consent(db, manuscript_id, user))


@router.post(
    "/manuscripts/{manuscript_id}/files",
    response_model=AuthorFileView,
    status_code=status.HTTP_201_CREATED,
)
async def add_file(
    manuscript_id: uuid.UUID,
    user: CurrentUser,
    file: UploadFile,
    stage: FileStage = Form(...),
    component: FileComponent | None = Form(None),
    db: AsyncSession = Depends(get_db),
) -> AuthorFileView:
    data = await read_upload(file)
    row, number = await service.add_draft_file(
        db,
        manuscript_id,
        user,
        stage=stage,
        component=component,
        data=data,
        filename=file.filename or "upload",
    )
    return _file_view(row, number)


@router.delete(
    "/manuscripts/{manuscript_id}/files/{file_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_file(
    manuscript_id: uuid.UUID,
    file_id: uuid.UUID,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> Response:
    await service.remove_draft_file(db, manuscript_id, user, file_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/manuscripts/{manuscript_id}/submit", response_model=SubmitOut)
async def submit_manuscript(
    manuscript_id: uuid.UUID,
    body: SubmitIn,
    user: User = Depends(require_verified_email),
    db: AsyncSession = Depends(get_db),
) -> SubmitOut:
    m, version, settings = await submit(
        db, manuscript_id, user, license_agreed=body.license_agreed
    )
    return SubmitOut(
        id=m.id,
        number=m.number,
        display_number=display_number(settings.short_name, m.number),
        editorial_state=m.editorial_state,
        version_number=version.number,
        submitted_at=version.submitted_at,
        waiting_for_coauthors=await coauthors.is_waiting(db, m.id),
    )


@router.post(
    "/manuscripts/{manuscript_id}/extract",
    response_model=ExtractionOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Fill in from my file (AI); the results are suggestions",
)
async def extract(
    manuscript_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> ExtractionOut:
    job = await suggestions.start_extraction(db, manuscript_id, user)
    return ExtractionOut(job_id=job.id, status="queued")


@router.get("/manuscripts/{manuscript_id}/suggestions", response_model=SuggestionsView)
async def get_suggestions(
    manuscript_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> SuggestionsView:
    run, values = await suggestions.latest_suggestion(db, manuscript_id, user)
    return SuggestionsView(run_id=run.id, disposition=run.disposition.value, **values)


@router.post(
    "/manuscripts/{manuscript_id}/suggestions/{run_id}/review",
    response_model=ReviewSuggestionsOut,
)
async def review_suggestions(
    manuscript_id: uuid.UUID,
    run_id: uuid.UUID,
    body: ReviewSuggestionsIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ReviewSuggestionsOut:
    choices = body.model_dump(exclude_none=True)
    choices["contributors"] = [c and c.model_dump() for c in body.contributors]
    choices["references"] = [c and c.model_dump() for c in body.references]
    disposition = await suggestions.review(db, manuscript_id, user, run_id, choices)
    return ReviewSuggestionsOut(disposition=disposition.value)


# ── Co-author confirmation (R5) ────────────────────────────────────────────


async def optional_user(
    access_token: str | None = Cookie(default=None, alias="access_token"),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> User | None:
    """The signed-in user, or None: the emailed link works signed out too."""
    if not access_token:
        return None
    try:
        return await get_current_user(access_token, db, redis)
    except HTTPException:
        return None


def _invalid_link() -> HTTPException:
    return problem(
        400,
        "invalid-or-expired-link",
        "Invalid Link",
        "This link is invalid or has expired",
    )


@router.post(
    "/manuscripts/{manuscript_id}/coauthors/{contributor_id}/resend",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def resend_coauthor_link(
    manuscript_id: uuid.UUID,
    contributor_id: uuid.UUID,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> Response:
    await coauthors.resend(db, manuscript_id, user, contributor_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/manuscripts/{manuscript_id}/coauthors/cancel",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def cancel_coauthor_wait(
    manuscript_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> Response:
    await coauthors.cancel(db, manuscript_id, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/coauthor-confirmations/peek", response_model=CoauthorRequestView)
async def peek_coauthor_request(body: TokenIn, db: AsyncSession = Depends(get_db)):
    try:
        return CoauthorRequestView(**await coauthors.peek(db, body.token))
    except TokenInvalid:
        raise _invalid_link() from None


@router.post("/coauthor-confirmations/confirm", response_model=ConfirmOut)
async def confirm_authorship(
    body: TokenIn,
    db: AsyncSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> ConfirmOut:
    try:
        return ConfirmOut(submitted=await coauthors.confirm(db, body.token, user))
    except TokenInvalid:
        await db.rollback()
        raise _invalid_link() from None


@router.post("/coauthor-confirmations/decline", status_code=status.HTTP_204_NO_CONTENT)
async def decline_authorship(
    body: DeclineIn, db: AsyncSession = Depends(get_db)
) -> Response:
    try:
        await coauthors.decline(db, body.token, body.reason)
    except TokenInvalid:
        await db.rollback()
        raise _invalid_link() from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
