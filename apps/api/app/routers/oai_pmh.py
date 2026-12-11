"""
OAI-PMH 2.0 endpoint for the whole instance (task X6; m2-domain-model
decision 8), behind `feature_oai_pmh`. GET takes the arguments in the query,
POST in an application/x-www-form-urlencoded body.

    GET|POST /oai?verb=Identify
"""

from urllib.parse import parse_qsl

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import limiter
from app.indexing.oai import protocol

router = APIRouter(tags=["oai-pmh"])


async def _answer(request: Request, pairs: list[tuple[str, str]], db: AsyncSession):
    if not settings.feature_oai_pmh:
        raise HTTPException(status_code=404, detail="Not Found")
    base_url = str(request.url.replace(query=""))
    body = await protocol.respond(db, pairs, base_url)
    return Response(content=body, media_type="text/xml; charset=utf-8")


@router.get("/oai")
@limiter.limit("120/minute")
async def oai_get(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    return await _answer(request, request.query_params.multi_items(), db)


@router.post("/oai")
@limiter.limit("120/minute")
async def oai_post(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    pairs = parse_qsl((await request.body()).decode(), keep_blank_values=True)
    return await _answer(request, pairs, db)
