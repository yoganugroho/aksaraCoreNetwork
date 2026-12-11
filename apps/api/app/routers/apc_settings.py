"""
A journal's APC prices and how to pay them, for its manager.

    GET /journals/{journal_id}/apc-settings
    PUT /journals/{journal_id}/apc-settings   only the fields sent change
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.apc import settings as service
from app.core.database import get_db
from app.core.dependencies import JournalAccess, require_journal_role
from app.models.journal_membership import RoleEnum
from app.schemas.apc_settings import ApcSettingsIn, ApcSettingsView

router = APIRouter(tags=["apc"])

Manager = Annotated[
    JournalAccess, Depends(require_journal_role(RoleEnum.JOURNAL_MANAGER))
]


@router.get("/journals/{journal_id}/apc-settings", response_model=ApcSettingsView)
async def get_settings(
    access: Manager, db: AsyncSession = Depends(get_db)
) -> ApcSettingsView:
    return service.view(await service.get(db, access.journal.id))


@router.put("/journals/{journal_id}/apc-settings", response_model=ApcSettingsView)
async def put_settings(
    body: ApcSettingsIn, access: Manager, db: AsyncSession = Depends(get_db)
) -> ApcSettingsView:
    return service.view(await service.save(db, access.journal.id, access.user, body))
