"""
JATS front-matter download for a published article (task X15), behind
`feature_jats_export`. 404 for what isn't public, 410 when withdrawn.

    GET /public/journals/{short_name}/articles/{article_id}/jats.xml
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import limiter
from app.indexing import jats
from app.publishing import public
from app.routers.public_articles import _gone

router = APIRouter(prefix="/public/journals", tags=["public"])


@router.get("/{short_name}/articles/{article_id}/jats.xml", response_model=None)
@limiter.limit("60/minute")
async def article_jats(
    request: Request,
    short_name: str,
    article_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> Response | JSONResponse:
    if not settings.feature_jats_export:
        raise HTTPException(status_code=404, detail="Not Found")
    try:
        root = await jats.document(db, short_name, article_id)
    except public.ArticleWithdrawnError as gone:
        return _gone(gone)
    return Response(
        content=jats.serialize(root),
        media_type="application/xml; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="{article_id}.jats.xml"'},
    )
