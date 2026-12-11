"""
A journal's public site content (SPEC-journal-setup R8, R9): staff read,
the manager changes. Template, font and accent save through the settings
PATCH; this router holds the images, the editorial board and the
"Indexed in" badges.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import JournalAccess, require_journal_role
from app.core.permissions import STAFF_ROLES
from app.journal_setup import site
from app.models.journal_membership import RoleEnum
from app.models.journal_site import AssetKind
from app.schemas.journal_site import (
    AssetRead,
    BoardMemberWrite,
    BoardOrder,
    IndexerWrite,
    SiteRead,
)
from app.services.storage_service import StorageService

router = APIRouter(prefix="/journals", tags=["journal-site"])

Staff = Annotated[JournalAccess, Depends(require_journal_role(*STAFF_ROLES))]
Manager = Annotated[
    JournalAccess, Depends(require_journal_role(RoleEnum.JOURNAL_MANAGER))
]
DB = Annotated[AsyncSession, Depends(get_db)]

# Read at most this much of an upload; the per-kind limits are lower.
_READ_LIMIT = 5 * 1024 * 1024 + 1


@router.get("/{journal_id}/site", response_model=SiteRead)
async def get_site(access: Staff, db: DB) -> SiteRead:
    return await site.site_view(db, access.journal)


@router.post(
    "/{journal_id}/assets",
    response_model=AssetRead,
    status_code=status.HTTP_201_CREATED,
)
async def upload_asset(
    access: Manager,
    db: DB,
    kind: Annotated[AssetKind, Form()],
    file: Annotated[UploadFile, File(description="PNG, JPEG or WebP")],
) -> AssetRead:
    data = await file.read(_READ_LIMIT)
    return await site.upload_asset(
        db, access.journal, kind, data, user_id=access.user.id, storage=StorageService()
    )


@router.delete(
    "/{journal_id}/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_asset(access: Manager, db: DB, asset_id: uuid.UUID) -> Response:
    await site.delete_asset(
        db, access.journal, asset_id, user_id=access.user.id, storage=StorageService()
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{journal_id}/board", response_model=SiteRead, status_code=status.HTTP_201_CREATED
)
async def add_board_member(access: Manager, db: DB, body: BoardMemberWrite) -> SiteRead:
    return await site.add_member(db, access.journal, body, user_id=access.user.id)


@router.put("/{journal_id}/board/order", response_model=SiteRead)
async def reorder_board(access: Manager, db: DB, body: BoardOrder) -> SiteRead:
    return await site.reorder(db, access.journal, body.ids, user_id=access.user.id)


@router.put("/{journal_id}/board/{member_id}", response_model=SiteRead)
async def update_board_member(
    access: Manager, db: DB, member_id: uuid.UUID, body: BoardMemberWrite
) -> SiteRead:
    return await site.update_member(
        db,
        access.journal,
        member_id,
        body,
        user_id=access.user.id,
        storage=StorageService(),
    )


@router.delete("/{journal_id}/board/{member_id}", response_model=SiteRead)
async def remove_board_member(
    access: Manager, db: DB, member_id: uuid.UUID
) -> SiteRead:
    return await site.remove_member(
        db, access.journal, member_id, user_id=access.user.id, storage=StorageService()
    )


@router.post(
    "/{journal_id}/indexers",
    response_model=SiteRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_indexer(access: Manager, db: DB, body: IndexerWrite) -> SiteRead:
    return await site.add_indexer(db, access.journal, body, user_id=access.user.id)


@router.put("/{journal_id}/indexers/order", response_model=SiteRead)
async def reorder_indexers(access: Manager, db: DB, body: BoardOrder) -> SiteRead:
    return await site.reorder_indexers(
        db, access.journal, body.ids, user_id=access.user.id
    )


@router.put("/{journal_id}/indexers/{indexer_id}", response_model=SiteRead)
async def update_indexer(
    access: Manager, db: DB, indexer_id: uuid.UUID, body: IndexerWrite
) -> SiteRead:
    return await site.update_indexer(
        db,
        access.journal,
        indexer_id,
        body,
        user_id=access.user.id,
        storage=StorageService(),
    )


@router.delete("/{journal_id}/indexers/{indexer_id}", response_model=SiteRead)
async def remove_indexer(access: Manager, db: DB, indexer_id: uuid.UUID) -> SiteRead:
    return await site.remove_indexer(
        db, access.journal, indexer_id, user_id=access.user.id, storage=StorageService()
    )
