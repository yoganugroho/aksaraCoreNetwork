"""
A journal's indexing settings (tasks/indexing X9), for its manager.

    GET /journals/{journal_id}/indexing-settings
    PUT /journals/{journal_id}/indexing-settings   only the fields sent change
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import JournalAccess, require_journal_role
from app.indexing import settings as service
from app.models.journal_membership import RoleEnum
from app.schemas.indexing_settings import IndexingSettingsIn, IndexingSettingsView

router = APIRouter(tags=["indexing"])

Manager = Annotated[
    JournalAccess, Depends(require_journal_role(RoleEnum.JOURNAL_MANAGER))
]


@router.get(
    "/journals/{journal_id}/indexing-settings", response_model=IndexingSettingsView
)
async def get_settings(
    access: Manager, db: AsyncSession = Depends(get_db)
) -> IndexingSettingsView:
    return service.view(await service.get(db, access.journal.id))


@router.put(
    "/journals/{journal_id}/indexing-settings", response_model=IndexingSettingsView
)
async def put_settings(
    body: IndexingSettingsIn, access: Manager, db: AsyncSession = Depends(get_db)
) -> IndexingSettingsView:
    return service.view(await service.save(db, access.journal.id, access.user, body))
