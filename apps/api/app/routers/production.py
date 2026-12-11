"""
Production after acceptance (SPEC-production R1, R2; task T3). Staff routes
are for the handling editor and the editor-in-chief; answers are for the
submitter or the corresponding author. Reviewers never reach any of them.

    GET  /manuscripts/{id}/production                                   staff or author view (R5)
    POST /manuscripts/{id}/production/skip-copyedit                     {note}
    POST /manuscripts/{id}/production/copyedit-rounds                   form: note, file
    POST /manuscripts/{id}/production/copyedit-rounds/{n}/approve       form: note?
    POST /manuscripts/{id}/production/copyedit-rounds/{n}/request-changes
                                                                        form: note, file?
    POST /manuscripts/{id}/production/galleys                           form: file (PDF)
    POST /manuscripts/{id}/production/proofs                            proof of the galley
    POST /manuscripts/{id}/production/proofs/{pid}/approve              form: note?
    POST /manuscripts/{id}/production/proofs/{pid}/corrections          form: note, file?
    POST /manuscripts/{id}/production/proofs/{pid}/sign-off             form: reason?

    GET  /journals/{journal_id}/production-queue                        staff (R5)
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Form, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser, JournalAccess, require_journal_role
from app.core.permissions import STAFF_ROLES
from app.files.service import read_upload
from app.production import service, views
from app.schemas.production import (
    GalleyView,
    ProductionQueue,
    ProductionView,
    ProofView,
    RoundView,
    SkipIn,
    StateView,
)

router = APIRouter(
    prefix="/manuscripts/{manuscript_id}/production", tags=["production"]
)


queue_router = APIRouter(tags=["production"])

Staff = Annotated[JournalAccess, Depends(require_journal_role(*STAFF_ROLES))]


@router.get("", response_model=ProductionView)
async def production_view(
    manuscript_id: uuid.UUID,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ProductionView:
    return ProductionView.model_validate(await views.view(db, manuscript_id, user))


@queue_router.get(
    "/journals/{journal_id}/production-queue", response_model=ProductionQueue
)
async def production_queue(
    access: Staff, db: AsyncSession = Depends(get_db)
) -> ProductionQueue:
    return ProductionQueue(items=await views.queue(db, access))


@router.post("/skip-copyedit", response_model=StateView)
async def skip_copyedit(
    manuscript_id: uuid.UUID,
    body: SkipIn,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> StateView:
    m = await service.skip_copyedit(db, manuscript_id, user, body.note)
    return StateView(editorial_state=m.editorial_state)


@router.post(
    "/copyedit-rounds", response_model=RoundView, status_code=status.HTTP_201_CREATED
)
async def send_round(
    manuscript_id: uuid.UUID,
    file: UploadFile,
    user: CurrentUser,
    note: str = Form(...),
    db: AsyncSession = Depends(get_db),
) -> RoundView:
    rnd = await service.send_round(
        db,
        manuscript_id,
        user,
        note=note,
        data=await read_upload(file),
        filename=file.filename or "copyedit",
    )
    return RoundView.model_validate(rnd)


@router.post("/copyedit-rounds/{number}/approve", response_model=RoundView)
async def approve(
    manuscript_id: uuid.UUID,
    number: int,
    user: CurrentUser,
    note: str | None = Form(None),
    db: AsyncSession = Depends(get_db),
) -> RoundView:
    rnd = await service.approve(db, manuscript_id, number, user, note)
    return RoundView.model_validate(rnd)


@router.post("/copyedit-rounds/{number}/request-changes", response_model=RoundView)
async def request_changes(
    manuscript_id: uuid.UUID,
    number: int,
    user: CurrentUser,
    note: str | None = Form(None),
    file: UploadFile | None = None,
    db: AsyncSession = Depends(get_db),
) -> RoundView:
    rnd = await service.request_changes(
        db,
        manuscript_id,
        number,
        user,
        note=note,
        data=await read_upload(file) if file else None,
        filename=file.filename if file else None,
    )
    return RoundView.model_validate(rnd)


@router.post("/galleys", response_model=GalleyView, status_code=status.HTTP_201_CREATED)
async def upload_galley(
    manuscript_id: uuid.UUID,
    file: UploadFile,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> GalleyView:
    f, warnings = await service.upload_galley(
        db,
        manuscript_id,
        user,
        data=await read_upload(file),
        filename=file.filename or "galley.pdf",
    )
    return GalleyView(
        file_id=f.id,
        original_filename=f.original_filename,
        size_bytes=f.size_bytes,
        uploaded_at=f.created_at,
        warnings=warnings,
    )


@router.post("/proofs", response_model=ProofView, status_code=status.HTTP_201_CREATED)
async def request_proof(
    manuscript_id: uuid.UUID,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ProofView:
    return ProofView.model_validate(
        await service.request_proof(db, manuscript_id, user)
    )


@router.post("/proofs/{proof_id}/approve", response_model=ProofView)
async def approve_proof(
    manuscript_id: uuid.UUID,
    proof_id: uuid.UUID,
    user: CurrentUser,
    note: str | None = Form(None),
    db: AsyncSession = Depends(get_db),
) -> ProofView:
    return ProofView.model_validate(
        await service.approve_proof(db, manuscript_id, proof_id, user, note)
    )


@router.post("/proofs/{proof_id}/corrections", response_model=ProofView)
async def send_corrections(
    manuscript_id: uuid.UUID,
    proof_id: uuid.UUID,
    user: CurrentUser,
    note: str | None = Form(None),
    file: UploadFile | None = None,
    db: AsyncSession = Depends(get_db),
) -> ProofView:
    proof = await service.send_corrections(
        db,
        manuscript_id,
        proof_id,
        user,
        note=note,
        data=await read_upload(file) if file else None,
        filename=file.filename if file else None,
    )
    return ProofView.model_validate(proof)


@router.post("/proofs/{proof_id}/sign-off", response_model=ProofView)
async def sign_off(
    manuscript_id: uuid.UUID,
    proof_id: uuid.UUID,
    user: CurrentUser,
    reason: str | None = Form(None),
    db: AsyncSession = Depends(get_db),
) -> ProofView:
    return ProofView.model_validate(
        await service.sign_off(db, manuscript_id, proof_id, user, reason)
    )
