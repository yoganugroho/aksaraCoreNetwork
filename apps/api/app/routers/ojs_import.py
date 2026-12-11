"""
OJS imports (SPEC-ojs-import R1), for the journal's manager, behind
`feature_ojs_importer`.

    POST /journals/{journal_id}/imports[?ojs_base_url=…]   the export as the body
    GET  /journals/{journal_id}/imports                    runs, newest first
    GET  /journals/{journal_id}/imports/{run_id}           status and report
    PUT  /journals/{journal_id}/imports/{run_id}/fills     while READY (R8)
    POST /journals/{journal_id}/imports/{run_id}/confirm   READY → IMPORTING

The upload is the raw export (Content-Type application/xml), streamed to a
temp file and from there to storage; then the dry run is queued.
"""

import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import JournalAccess, require_journal_role
from app.models.journal_membership import RoleEnum
from app.ojs_import import fills, runner, runs
from app.schemas.ojs_import import FillsIn, ImportRunRow, ImportRunView

router = APIRouter(tags=["ojs-import"])

Manager = Annotated[
    JournalAccess, Depends(require_journal_role(RoleEnum.JOURNAL_MANAGER))
]


def _enabled() -> None:
    if not settings.feature_ojs_importer:
        raise HTTPException(status_code=404)


@router.post(
    "/journals/{journal_id}/imports",
    response_model=ImportRunView,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_enabled)],
)
async def upload(
    request: Request,
    access: Manager,
    ojs_base_url: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> ImportRunView:
    tmp = Path(tempfile.mkdtemp(prefix="ojs-upload-"))
    try:
        path = tmp / "export.xml"
        await runs.save_upload(request.stream(), path)
        run = await runs.start(db, access.journal.id, access.user, path, ojs_base_url)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    from app.workers.import_tasks import dry_run

    dry_run.delay(str(run.id))
    return run


@router.get(
    "/journals/{journal_id}/imports",
    response_model=list[ImportRunRow],
    dependencies=[Depends(_enabled)],
)
async def list_runs(
    access: Manager, db: AsyncSession = Depends(get_db)
) -> list[ImportRunRow]:
    return [
        ImportRunRow(
            id=r.id,
            status=r.status,
            ojs_version=r.ojs_version,
            summary=runs.summary(r),
            created_by=r.created_by,
            confirmed_at=r.confirmed_at,
            created_at=r.created_at,
        )
        for r in await runs.list_runs(db, access.journal.id)
    ]


@router.get(
    "/journals/{journal_id}/imports/{run_id}",
    response_model=ImportRunView,
    dependencies=[Depends(_enabled)],
)
async def get_run(
    run_id: uuid.UUID, access: Manager, db: AsyncSession = Depends(get_db)
) -> ImportRunView:
    return await runs.get_run(db, access.journal.id, run_id)


@router.put(
    "/journals/{journal_id}/imports/{run_id}/fills",
    response_model=ImportRunView,
    dependencies=[Depends(_enabled)],
)
async def put_fills(
    run_id: uuid.UUID,
    body: FillsIn,
    access: Manager,
    db: AsyncSession = Depends(get_db),
) -> ImportRunView:
    run = await fills.save(db, access.journal.id, run_id, access.user, body)
    from app.workers.import_tasks import dry_run

    dry_run.delay(str(run.id))
    return run


@router.post(
    "/journals/{journal_id}/imports/{run_id}/confirm",
    response_model=ImportRunView,
    dependencies=[Depends(_enabled)],
)
async def confirm(
    run_id: uuid.UUID, access: Manager, db: AsyncSession = Depends(get_db)
) -> ImportRunView:
    run = await runner.confirm(db, access.journal.id, run_id, access.user)
    from app.workers.import_tasks import run_import

    run_import.delay(str(run.id))
    return run
