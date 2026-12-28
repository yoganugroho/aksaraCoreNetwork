"""
Language packs for the web interface (tasks/web-i18n L3).

    POST   /admin/language-packs           the pack file as the JSON body (super admin)
    GET    /admin/language-packs           installed packs, with who and when (super admin)
    DELETE /admin/language-packs/{locale}  (super admin; English can't be removed)
    GET    /i18n/packs                     installed packs (public, never reused from a cache)
    GET    /i18n/packs/{locale}            one pack's messages (public, cacheable)
"""

import json
import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_platform_role
from app.core.errors import problem
from app.i18n import service
from app.i18n.packs import PackError
from app.models.journal_membership import RoleEnum
from app.models.language_pack import LanguagePack
from app.models.user import User

admin_router = APIRouter(prefix="/admin/language-packs", tags=["admin"])
public_router = APIRouter(prefix="/i18n/packs", tags=["i18n"])

SuperAdmin = Annotated[User, Depends(require_platform_role(RoleEnum.SUPER_ADMIN))]
CACHE = "public, max-age=300"


class PackSummary(BaseModel):
    locale: str
    name: str
    version: str
    translated: int
    total: int
    coverage: float


class InstalledPack(PackSummary):
    installed_by: uuid.UUID | None
    installed_at: datetime


class InstallResult(InstalledPack):
    dropped: list[str]


def _summary(row: LanguagePack) -> dict[str, Any]:
    return {
        "locale": row.locale,
        "name": row.name,
        "version": row.version,
        "translated": row.translated,
        "total": row.total,
        "coverage": round(row.translated / row.total, 4) if row.total else 0.0,
    }


@admin_router.post(
    "", response_model=InstallResult, status_code=status.HTTP_201_CREATED
)
async def install_pack(
    request: Request, user: SuperAdmin, db: AsyncSession = Depends(get_db)
) -> dict:
    body = await service.read_body(request.stream())
    try:
        pack = json.loads(body)
    except ValueError:
        raise problem(422, "validation", "Pack Refused", "The pack isn't valid JSON")
    try:
        row, checked = await service.install(db, pack, user.id)
    except PackError as error:
        raise service.refused(error)
    return {
        **_summary(row),
        "installed_by": row.installed_by,
        "installed_at": row.installed_at,
        "dropped": checked.dropped,
    }


@admin_router.get("", response_model=list[InstalledPack])
async def list_installed(
    user: SuperAdmin, db: AsyncSession = Depends(get_db)
) -> list[dict]:
    return [
        {**_summary(r), "installed_by": r.installed_by, "installed_at": r.installed_at}
        for r in await service.installed(db)
    ]


@admin_router.delete("/{locale}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_pack(
    locale: str, user: SuperAdmin, db: AsyncSession = Depends(get_db)
) -> None:
    if locale == "en":
        raise problem(409, "english", "English Stays", "English comes with the app")
    if not await service.remove(db, locale):
        raise HTTPException(status_code=404, detail="No such language pack")


@public_router.get("", response_model=list[PackSummary])
async def list_packs(
    response: Response, db: AsyncSession = Depends(get_db)
) -> list[dict]:
    # A cached list would hide a pack that was just installed
    response.headers["Cache-Control"] = "no-cache"
    return [_summary(r) for r in await service.installed(db)]


@public_router.get("/{locale}")
async def get_pack(
    locale: str, response: Response, db: AsyncSession = Depends(get_db)
) -> dict:
    row = await db.get(LanguagePack, locale)
    if row is None:
        raise HTTPException(status_code=404, detail="No such language pack")
    response.headers["Cache-Control"] = CACHE
    return {
        "locale": row.locale,
        "name": row.name,
        "version": row.version,
        "messages": row.messages,
    }
