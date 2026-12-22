"""
Published issues and articles, without sign-in (SPEC-publishing R6; task
PB5). What the public pages, harvesters and indexers read.

    GET /public/journals/{short_name}/issues                     published, newest first
    GET /public/journals/{short_name}/issues/{issue_id}          table of contents
    GET /public/journals/{short_name}/articles/{article_id}      the article; 410 when withdrawn
    GET /public/journals/{short_name}/articles/{article_id}/pdf  its galley, streamed
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import SITE_READS, limiter
from app.publishing import public
from app.schemas.public_articles import PublicArticle, PublicIssueRow, PublicToc

router = APIRouter(prefix="/public/journals", tags=["public"])


def _gone(withdrawn: public.ArticleWithdrawnError) -> JSONResponse:
    return JSONResponse(
        status_code=410,
        content=jsonable_encoder(
            {
                "type": "https://aksara.science/errors/withdrawn",
                "title": "Withdrawn",
                "status": 410,
                "detail": "This article was withdrawn",
                "tombstone": withdrawn.tombstone,
            }
        ),
    )


@router.get("/{short_name}/issues", response_model=list[PublicIssueRow])
@limiter.limit(SITE_READS)
async def published_issues(
    request: Request, short_name: str, db: AsyncSession = Depends(get_db)
) -> list[dict[str, Any]]:
    return await public.published_issues(db, short_name)


@router.get("/{short_name}/issues/{issue_id}", response_model=PublicToc)
@limiter.limit(SITE_READS)
async def table_of_contents(
    request: Request,
    short_name: str,
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await public.table_of_contents(db, short_name, issue_id)


@router.get(
    "/{short_name}/articles/{article_id}",
    response_model=PublicArticle,
    responses={410: {"description": "Withdrawn: a problem body with a `tombstone`"}},
)
@limiter.limit(SITE_READS)
async def article(
    request: Request,
    short_name: str,
    article_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> Any:
    try:
        return await public.article(db, short_name, article_id)
    except public.ArticleWithdrawnError as gone:
        return _gone(gone)


@router.get("/{short_name}/articles/{article_id}/pdf", response_model=None)
@limiter.limit("60/minute")
async def article_pdf(
    request: Request,
    short_name: str,
    article_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse | JSONResponse:
    try:
        chunks, length, name = await public.pdf(db, short_name, article_id)
    except public.ArticleWithdrawnError as gone:
        return _gone(gone)
    headers = {
        "Content-Disposition": f'inline; filename="{name}"',
        "Cache-Control": "public, max-age=86400",
        "X-Content-Type-Options": "nosniff",
    }
    if length is not None:
        headers["Content-Length"] = str(length)
    return StreamingResponse(chunks, media_type="application/pdf", headers=headers)
