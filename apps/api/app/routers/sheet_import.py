"""
Past issues from a sheet (CSV or XLSX), for the journal manager and
editor-in-chief.

    GET  /sheet-import/template.csv                    the columns, with an example row
    POST /journals/{journal_id}/sheet-import/preview   form: file. Writes nothing
    POST /journals/{journal_id}/sheet-import           form: file. All or nothing
"""

import uuid

from fastapi import APIRouter, Depends, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser
from app.schemas.sheet_import import SheetImportDone, SheetPreview
from app.sheet_import import service
from app.sheet_import.parser import MAX_BYTES, template_csv

router = APIRouter(tags=["sheet-import"])


@router.get("/sheet-import/template.csv")
async def template() -> Response:
    return Response(
        template_csv(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="past-issues.csv"'},
    )


@router.post("/journals/{journal_id}/sheet-import/preview", response_model=SheetPreview)
async def preview(
    journal_id: uuid.UUID,
    file: UploadFile,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> SheetPreview:
    data = await file.read(MAX_BYTES + 1)
    return SheetPreview(**await service.preview(db, journal_id, user, data))


@router.post(
    "/journals/{journal_id}/sheet-import",
    response_model=SheetImportDone,
    status_code=status.HTTP_201_CREATED,
)
async def run(
    journal_id: uuid.UUID,
    file: UploadFile,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> SheetImportDone:
    data = await file.read(MAX_BYTES + 1)
    return SheetImportDone(issue_ids=await service.run(db, journal_id, user, data))
