"""
Issues and articles for the journal manager and editor-in-chief
(SPEC-publishing R1, R2; task PB2).

    POST   /journals/{journal_id}/issues        {volume?, number?, year, title?, cover_date?}
    GET    /journals/{journal_id}/issues        newest first
    GET    /issues/{issue_id}                   with its articles, in order
    PUT    /issues/{issue_id}/order             {article_ids}: every article once
    GET    /issues/{issue_id}/publish-check     what each article is missing (R4)
    POST   /issues/{issue_id}/publish           all or nothing (R4)
    POST   /issues/{issue_id}/articles          {manuscript_id}: schedule a signed-off paper
    POST   /journals/{journal_id}/articles      form: article (JSON), file (PDF): hand entry
    GET    /articles/{article_id}               with its texts, contributors, references, galleys
    PUT    /articles/{article_id}               edit: only the fields sent change (R3)
    PUT    /articles/{article_id}/doi           {doi}: refused once registered
    PUT    /articles/{article_id}/galley        form: file (PDF): an imported article's PDF
    DELETE /articles/{article_id}               unschedule (never published)
    POST   /articles/{article_id}/withdraw      {reason} (R5)
    POST   /articles/{article_id}/translations  {language}: AI translation (PB8)
    POST   /articles/{article_id}/texts/{language}/approve
    POST   /manuscripts/{id}/translations       the submitter, in their draft
    POST   /manuscripts/{id}/texts/{language}/approve
    POST   /articles/{article_id}/references/structure           AI drafts (PB9)
    POST   /articles/{article_id}/references/structure/{run}/decide   {accepted}
"""

import uuid

from fastapi import APIRouter, Depends, Form, Response, UploadFile, status
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser
from app.files.service import read_upload
from app.publishing import references, service, translation
from app.schemas.publishing import (
    ArticleDetail,
    ArticleEdit,
    ArticleIn,
    ArticleView,
    DecideIn,
    DoiIn,
    IssueDetail,
    IssueIn,
    IssueView,
    OrderIn,
    PublishCheck,
    ReferenceDrafts,
    ScheduleIn,
    StructuredReference,
    TranslatedText,
    TranslateIn,
    WithdrawIn,
)
from app.submissions.service import problem

router = APIRouter(tags=["publishing"])


@router.post(
    "/journals/{journal_id}/issues",
    response_model=IssueView,
    status_code=status.HTTP_201_CREATED,
)
async def create_issue(
    journal_id: uuid.UUID,
    body: IssueIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> IssueView:
    return IssueView.model_validate(
        await service.create_issue(db, journal_id, user, body)
    )


@router.get("/journals/{journal_id}/issues", response_model=list[IssueView])
async def list_issues(
    journal_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> list[IssueView]:
    return [
        IssueView.model_validate(i)
        for i in await service.list_issues(db, journal_id, user)
    ]


async def _detail(db: AsyncSession, issue_id: uuid.UUID, user) -> IssueDetail:
    issue, rows = await service.issue_detail(db, issue_id, user)
    return IssueDetail(**IssueView.model_validate(issue).model_dump(), articles=rows)


@router.get("/issues/{issue_id}", response_model=IssueDetail)
async def get_issue(
    issue_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> IssueDetail:
    return await _detail(db, issue_id, user)


@router.put("/issues/{issue_id}/order", response_model=IssueDetail)
async def reorder(
    issue_id: uuid.UUID,
    body: OrderIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> IssueDetail:
    await service.reorder(db, issue_id, user, body.article_ids)
    return await _detail(db, issue_id, user)


@router.post(
    "/issues/{issue_id}/articles",
    response_model=ArticleView,
    status_code=status.HTTP_201_CREATED,
)
async def schedule(
    issue_id: uuid.UUID,
    body: ScheduleIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ArticleView:
    article = await service.schedule(db, issue_id, user, body.manuscript_id)
    return ArticleView.model_validate(article)


@router.post(
    "/journals/{journal_id}/articles",
    response_model=ArticleView,
    status_code=status.HTTP_201_CREATED,
)
async def enter_by_hand(
    journal_id: uuid.UUID,
    file: UploadFile,
    user: CurrentUser,
    article: str = Form(...),
    db: AsyncSession = Depends(get_db),
) -> ArticleView:
    try:
        body = ArticleIn.model_validate_json(article)
    except ValidationError as exc:
        errors = {
            ".".join(str(p) for p in e["loc"]) or "article": e["msg"]
            for e in exc.errors()
        }
        raise problem(
            422, "validation", "Invalid Article", "Some fields are not valid", errors
        ) from None
    created = await service.enter_by_hand(
        db,
        journal_id,
        user,
        body,
        data=await read_upload(file),
        filename=file.filename or "article.pdf",
    )
    return ArticleView.model_validate(created)


@router.get("/articles/{article_id}", response_model=ArticleDetail)
async def get_article(
    article_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> ArticleDetail:
    article, rows = await service.article_detail(db, article_id, user)
    return ArticleDetail(**ArticleView.model_validate(article).model_dump(), **rows)


@router.put("/articles/{article_id}", response_model=ArticleView)
async def edit_article(
    article_id: uuid.UUID,
    body: ArticleEdit,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ArticleView:
    return ArticleView.model_validate(
        await service.edit_article(db, article_id, user, body)
    )


@router.put("/articles/{article_id}/galley", response_model=ArticleView)
async def attach_galley(
    article_id: uuid.UUID,
    file: UploadFile,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ArticleView:
    article = await service.attach_imported_galley(
        db,
        article_id,
        user,
        data=await read_upload(file),
        filename=file.filename or "article.pdf",
    )
    return ArticleView.model_validate(article)


@router.put("/articles/{article_id}/doi", response_model=ArticleView)
async def set_doi(
    article_id: uuid.UUID,
    body: DoiIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ArticleView:
    return ArticleView.model_validate(
        await service.set_doi(db, article_id, user, body.doi)
    )


@router.delete("/articles/{article_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unschedule(
    article_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> Response:
    await service.unschedule(db, article_id, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/issues/{issue_id}/publish-check", response_model=PublishCheck)
async def publish_check(
    issue_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> PublishCheck:
    return PublishCheck(**await service.publish_check(db, issue_id, user))


@router.post("/issues/{issue_id}/publish", response_model=IssueView)
async def publish_issue(
    issue_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> IssueView:
    return IssueView.model_validate(await service.publish_issue(db, issue_id, user))


@router.post("/articles/{article_id}/withdraw", response_model=ArticleView)
async def withdraw(
    article_id: uuid.UUID,
    body: WithdrawIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ArticleView:
    return ArticleView.model_validate(
        await service.withdraw(db, article_id, user, body.reason)
    )


# ── AI translation (PB8) ──────────────────────────────────────────────────


@router.post("/articles/{article_id}/translations", response_model=TranslatedText)
async def translate_article(
    article_id: uuid.UUID,
    body: TranslateIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> TranslatedText:
    row = await translation.translate_article(db, article_id, user, body.language)
    return TranslatedText.model_validate(row)


@router.post(
    "/articles/{article_id}/texts/{language}/approve", response_model=TranslatedText
)
async def approve_article_text(
    article_id: uuid.UUID,
    language: str,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> TranslatedText:
    row = await translation.approve_article_text(db, article_id, user, language)
    return TranslatedText.model_validate(row)


@router.post("/manuscripts/{manuscript_id}/translations", response_model=TranslatedText)
async def translate_draft(
    manuscript_id: uuid.UUID,
    body: TranslateIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> TranslatedText:
    row = await translation.translate_draft(db, manuscript_id, user, body.language)
    return TranslatedText.model_validate(row)


@router.post(
    "/manuscripts/{manuscript_id}/texts/{language}/approve",
    response_model=TranslatedText,
)
async def approve_draft_text(
    manuscript_id: uuid.UUID,
    language: str,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> TranslatedText:
    row = await translation.approve_draft_text(db, manuscript_id, user, language)
    return TranslatedText.model_validate(row)


# ── AI reference structuring (PB9) ────────────────────────────────────────


@router.post(
    "/articles/{article_id}/references/structure", response_model=ReferenceDrafts
)
async def structure_references(
    article_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> ReferenceDrafts:
    return ReferenceDrafts(**await references.draft(db, article_id, user))


@router.post(
    "/articles/{article_id}/references/structure/{run_id}/decide",
    response_model=list[StructuredReference],
)
async def decide_references(
    article_id: uuid.UUID,
    run_id: uuid.UUID,
    body: DecideIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> list[StructuredReference]:
    rows = await references.decide(
        db, article_id, run_id, user, [a.model_dump() for a in body.accepted]
    )
    return [StructuredReference.model_validate(r) for r in rows]
