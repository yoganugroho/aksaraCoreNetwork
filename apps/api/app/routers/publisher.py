"""
The publisher portal.

    GET    /public/publisher                     profile and every journal, no sign-in
    GET    /public/publisher/{name}/{image_id}   the logo or cover, cached hard
    GET    /admin/publisher                      the profile (super admin)
    PATCH  /admin/publisher                      change the fields sent
    POST   /admin/publisher/{name}               upload the logo or cover; replaces it
    DELETE /admin/publisher/{name}               remove it
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import SITE_READS, limiter, require_platform_role
from app.models.journal_membership import RoleEnum
from app.models.user import User
from app.publisher import service
from app.schemas.publisher import PublicPublisher, PublisherRead, PublisherUpdate
from app.services.storage_service import StorageService, open_for_download

router = APIRouter(tags=["publisher"])

SuperAdmin = Annotated[User, Depends(require_platform_role(RoleEnum.SUPER_ADMIN))]
DB = Annotated[AsyncSession, Depends(get_db)]

# Read at most this much of an upload; the image rules may be lower.
_READ_LIMIT = 5 * 1024 * 1024 + 1


@router.get("/public/publisher", response_model=PublicPublisher)
@limiter.limit(SITE_READS)
async def get_public_publisher(request: Request, db: DB) -> PublicPublisher:
    return await service.public_view(db)


@router.get("/public/publisher/{name}/{image_id}")
@limiter.limit("300/minute")
async def get_publisher_image(
    request: Request, name: service.ImageName, image_id: uuid.UUID, db: DB
) -> StreamingResponse:
    """An image id is never reused, so its bytes never change."""
    key, media_type = await service.image_object(db, name, image_id)
    chunks, length = await open_for_download(db, key)
    headers = {
        "Cache-Control": "public, max-age=86400, immutable",
        "ETag": f'"{image_id}"',
        "X-Content-Type-Options": "nosniff",
    }
    if length is not None:
        headers["Content-Length"] = str(length)
    return StreamingResponse(chunks, media_type=media_type, headers=headers)


@router.get("/admin/publisher", response_model=PublisherRead)
async def get_publisher(user: SuperAdmin, db: DB) -> PublisherRead:
    return await service.admin_view(db)


@router.patch("/admin/publisher", response_model=PublisherRead)
async def patch_publisher(
    body: PublisherUpdate, user: SuperAdmin, db: DB
) -> PublisherRead:
    return await service.update(db, body.model_dump(exclude_unset=True))


@router.post("/admin/publisher/{name}", response_model=PublisherRead)
async def upload_publisher_image(
    name: service.ImageName,
    user: SuperAdmin,
    db: DB,
    file: Annotated[UploadFile, File(description="PNG, JPEG or WebP")],
) -> PublisherRead:
    data = await file.read(_READ_LIMIT)
    return await service.upload_image(db, name, data, storage=StorageService())


@router.delete("/admin/publisher/{name}", response_model=PublisherRead)
async def delete_publisher_image(
    name: service.ImageName, user: SuperAdmin, db: DB
) -> PublisherRead:
    return await service.delete_image(db, name, storage=StorageService())
