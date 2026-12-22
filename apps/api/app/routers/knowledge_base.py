"""
Knowledge Base router — upload, list, and manage reviewer KB documents.

Endpoints:
    POST   /kb/                     — Upload a KB document
    GET    /kb/                     — List my KB documents
    GET    /kb/{kb_id}              — Get KB detail (chunk count, etc.)
    DELETE /kb/{kb_id}              — Delete KB document + chunks
    POST   /kb/{kb_id}/reindex      — Re-ingest KB document (re-embed)
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.database import get_db
from app.core.dependencies import CurrentUser

router = APIRouter()

ALLOWED_KB_TYPES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/plain",
    "text/markdown",
    "application/octet-stream",
}
ALLOWED_KB_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
MAX_KB_FILE_SIZE = 20 * 1024 * 1024  # 20 MB


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class KBDocumentRead(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    source_type: str
    chunk_count: int
    is_active: bool
    created_at: str

    class Config:
        from_attributes = True


class KBDocumentList(BaseModel):
    items: list[KBDocumentRead]
    total: int


class KBUploadResponse(BaseModel):
    id: uuid.UUID
    name: str
    chunk_count: int
    message: str


# ---------------------------------------------------------------------------
# Helper: get owner's KB with ownership check
# ---------------------------------------------------------------------------


async def _get_kb_or_404(kb_id: uuid.UUID, owner_id: uuid.UUID, db: AsyncSession):
    from sqlalchemy import select

    from app.models.reviewer_knowledge_base import ReviewerKB

    result = await db.execute(
        select(ReviewerKB).where(
            ReviewerKB.id == kb_id,
            ReviewerKB.owner_id == owner_id,
        )
    )
    kb = result.scalar_one_or_none()
    if kb is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Knowledge base document not found",
        )
    return kb


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/",
    status_code=status.HTTP_201_CREATED,
    response_model=KBUploadResponse,
    summary="Upload a knowledge base document",
)
async def upload_kb_document(
    current_user: CurrentUser,
    file: UploadFile = File(..., description="PDF, DOCX, or TXT — max 20 MB"),
    db: AsyncSession = Depends(get_db),
) -> KBUploadResponse:
    """
    Upload a document to the reviewer's personal knowledge base.
    The document is chunked and indexed immediately.
    """
    from sqlalchemy import select

    from app.models.ai_provider_config import AIProviderConfig
    from app.models.reviewer_knowledge_base import ReviewerKB
    from app.services.ai_provider_service import AIProviderService
    from app.services.kb_ingestion import extract_text, ingest_document
    from app.workers.ai_tasks import _default_model

    # Validate extension
    filename = file.filename or "document.pdf"
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_KB_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported file type. Allowed: {', '.join(ALLOWED_KB_EXTENSIONS)}",
        )

    # Check the size before loading it all into memory (security review M3)
    too_large = file.size is not None and file.size > MAX_KB_FILE_SIZE
    file_bytes = b"" if too_large else await file.read(MAX_KB_FILE_SIZE + 1)
    if too_large or len(file_bytes) > MAX_KB_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum size of {MAX_KB_FILE_SIZE // 1024 // 1024} MB",
        )

    # Get AI config for embeddings
    result = await db.execute(
        select(AIProviderConfig)
        .where(
            AIProviderConfig.owner_id == current_user.id,
            AIProviderConfig.is_active == True,  # noqa: E712
        )
        .limit(1)
    )
    config = result.scalar_one_or_none()

    provider, model, api_key, base_url = "openai", "gpt-4o", "", None
    if config:
        ai_service = AIProviderService()
        api_key = ai_service.decrypt_key(config.encrypted_api_key)
        provider = config.provider
        model = config.preferred_model or _default_model(provider)
        base_url = config.base_url

    # Create KB record
    kb = ReviewerKB(
        owner_id=current_user.id,
        name=filename,
        description=None,
        source_type="upload",
        is_active=True,
        # Original required columns
        category="general",
        original_filename=filename,
        file_path=f"kb/{current_user.id}/{filename}",
    )
    db.add(kb)
    await db.flush()  # Get ID before sync session

    await db.commit()
    await db.refresh(kb)

    # The request waits for ingestion, which makes one provider call per
    # chunk: a thread keeps other requests moving, and closing gives this
    # one's connection back. Text is extracted here because PyMuPDF is not
    # thread-safe.
    from app.ai_gateway import gateway
    from app.models.ai_run import Audience
    from app.models.domain_event import ActorType
    from app.workers.ai_tasks import _get_sync_session

    await db.close()
    text = extract_text(file_bytes, filename)
    sync_db = _get_sync_session()
    # Ingestion runs inside this request, so the route sets the gateway
    # context itself (SPEC-ai-gateway R1): the embeddings are the user's.
    try:
        with gateway.context(
            assistant="KB_EMBEDDING",
            audience=Audience.OWNER,
            requester_type=ActorType.USER,
            requester_id=current_user.id,
        ):
            chunk_count = await run_in_threadpool(
                ingest_document,
                db=sync_db,
                kb_id=str(kb.id),
                text=text,
                filename=filename,
                provider=provider,
                model=model,
                api_key=api_key,
                base_url=base_url,
            )
    finally:
        sync_db.close()

    return KBUploadResponse(
        id=kb.id,
        name=kb.name,
        chunk_count=chunk_count,
        message=f"Document indexed with {chunk_count} chunks.",
    )


@router.get(
    "/",
    response_model=KBDocumentList,
    summary="List my knowledge base documents",
)
async def list_kb_documents(
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> KBDocumentList:
    from sqlalchemy import func, select

    from app.models.reviewer_knowledge_base import ReviewerKB, ReviewerKBChunk

    result = await db.execute(
        select(ReviewerKB)
        .where(ReviewerKB.owner_id == current_user.id)
        .order_by(ReviewerKB.created_at.desc())
    )
    kbs = result.scalars().all()

    # Get chunk counts
    chunk_counts = {}
    if kbs:
        kb_ids = [k.id for k in kbs]
        count_result = await db.execute(
            select(ReviewerKBChunk.kb_id, func.count(ReviewerKBChunk.id))
            .where(ReviewerKBChunk.kb_id.in_(kb_ids))
            .group_by(ReviewerKBChunk.kb_id)
        )
        chunk_counts = dict(count_result.all())

    items = [
        KBDocumentRead(
            id=kb.id,
            name=kb.name,
            description=kb.description,
            source_type=kb.source_type,
            chunk_count=chunk_counts.get(kb.id, 0),
            is_active=kb.is_active,
            created_at=kb.created_at.isoformat(),
        )
        for kb in kbs
    ]
    return KBDocumentList(items=items, total=len(items))


@router.get(
    "/{kb_id}",
    response_model=KBDocumentRead,
    summary="Get KB document detail",
)
async def get_kb_document(
    kb_id: uuid.UUID,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> KBDocumentRead:
    from sqlalchemy import func, select

    from app.models.reviewer_knowledge_base import ReviewerKBChunk

    kb = await _get_kb_or_404(kb_id, current_user.id, db)

    count_result = await db.execute(
        select(func.count(ReviewerKBChunk.id)).where(ReviewerKBChunk.kb_id == kb_id)
    )
    chunk_count = count_result.scalar_one() or 0

    return KBDocumentRead(
        id=kb.id,
        name=kb.name,
        description=kb.description,
        source_type=kb.source_type,
        chunk_count=chunk_count,
        is_active=kb.is_active,
        created_at=kb.created_at.isoformat(),
    )


@router.delete(
    "/{kb_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a KB document and all its chunks",
)
async def delete_kb_document(
    kb_id: uuid.UUID,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    kb = await _get_kb_or_404(kb_id, current_user.id, db)

    # Cascade delete handled by DB FK, but explicit here for clarity
    await db.delete(kb)
    await db.commit()


@router.post(
    "/{kb_id}/reindex",
    summary="Re-ingest and re-embed a KB document",
)
async def reindex_kb_document(
    kb_id: uuid.UUID,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Re-run ingestion for a KB document (useful after changing AI provider)."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Re-indexing requires the original file. Store files in object storage first (Phase 1 feature).",
    )
