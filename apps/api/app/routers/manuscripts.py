"""
Manuscripts router — PDF upload, list, get detail, start AI review.

Endpoints:
    POST   /manuscripts/upload       — Upload PDF
    GET    /manuscripts/             — List my manuscripts
    GET    /manuscripts/{id}         — Get manuscript + AI jobs + download URL
    POST   /manuscripts/{id}/review  — Start AI review job
    GET    /manuscripts/{id}/review  — Get latest review result (convenience)
"""

import uuid

from fastapi import (
    APIRouter,
    Depends,
    File,
    Query,
    Request,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser, limiter
from app.files.service import read_upload
from app.schemas.manuscript import (
    ManuscriptDetail,
    ManuscriptList,
    ManuscriptRead,
    ManuscriptUpdate,
    StartReviewRequest,
)
from app.services.manuscript_service import ManuscriptService

router = APIRouter()


@router.post(
    "/upload",
    response_model=ManuscriptRead,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a manuscript PDF",
)
@limiter.limit("20/minute")
async def upload_manuscript(
    request: Request,
    current_user: CurrentUser,
    file: UploadFile = File(..., description="PDF file, max 50 MB"),
    db: AsyncSession = Depends(get_db),
) -> ManuscriptRead:
    """
    Upload a manuscript PDF to object storage.

    - Type and size are checked by the file service (SPEC-files R2): the
      type from the file's content, 415 or 413 as RFC 7807 problems
    - Creates version 1 and its SUBMISSION file; returns status=UPLOADED
    - Call POST `/manuscripts/{id}/review` to trigger AI review
    """
    service = ManuscriptService(db)
    return await service.upload(
        owner_id=current_user.id,
        data=await read_upload(file),
        original_filename=file.filename or "manuscript.pdf",
    )


@router.get(
    "/",
    response_model=ManuscriptList,
    summary="List my manuscripts",
)
async def list_manuscripts(
    current_user: CurrentUser,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> ManuscriptList:
    service = ManuscriptService(db)
    return await service.list_my_manuscripts(
        owner_id=current_user.id, skip=skip, limit=limit
    )


@router.get(
    "/{manuscript_id}",
    response_model=ManuscriptDetail,
    summary="Get manuscript detail with AI jobs and download URL",
)
async def get_manuscript(
    manuscript_id: uuid.UUID,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ManuscriptDetail:
    service = ManuscriptService(db)
    return await service.get_manuscript_detail(
        owner_id=current_user.id, manuscript_id=manuscript_id
    )


@router.post(
    "/{manuscript_id}/review",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start an AI peer review job",
)
async def start_review(
    manuscript_id: uuid.UUID,
    request: StartReviewRequest,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """
    Queue an AI review job for the manuscript.

    The job runs asynchronously via Celery.
    Poll `GET /manuscripts/{id}` to check `status` and view results in `ai_jobs`.
    """
    service = ManuscriptService(db)
    return await service.start_review(
        owner_id=current_user.id,
        manuscript_id=manuscript_id,
        request=request,
    )


@router.post(
    "/{manuscript_id}/extract-metadata",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start an AI metadata extraction job",
)
async def extract_metadata(
    manuscript_id: uuid.UUID,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> dict:
    service = ManuscriptService(db)
    return await service.start_extract_metadata(
        owner_id=current_user.id,
        manuscript_id=manuscript_id,
    )


@router.put(
    "/{manuscript_id}",
    response_model=ManuscriptRead,
    summary="Update manuscript metadata",
)
async def update_manuscript(
    manuscript_id: uuid.UUID,
    request: ManuscriptUpdate,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ManuscriptRead:
    service = ManuscriptService(db)
    return await service.update_manuscript(
        owner_id=current_user.id,
        manuscript_id=manuscript_id,
        update_data=request.model_dump(exclude_unset=True),
    )
