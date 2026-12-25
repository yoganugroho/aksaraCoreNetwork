"""
OJS imports (tasks/ojs-import OI6), on their own `imports` queue so a long
import never delays email, AI jobs or deposits. The export is read back from
object storage into a temp file, never into memory.
"""

import asyncio
import shutil
import tempfile
import uuid
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.workers.celery_app import celery_app


def _fetch(key: str, into: Path) -> None:
    from app.services.storage_service import StorageService

    chunks, _ = StorageService().open_object(key)
    with into.open("wb") as out:
        for chunk in chunks:
            out.write(chunk)


async def _run(run_id: uuid.UUID) -> str:
    from app.models.ojs_import import ImportRun
    from app.ojs_import.runner import run_import as import_run

    engine = create_async_engine(settings.database_url)
    tmp = Path(tempfile.mkdtemp(prefix="ojs-export-"))
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            run = await db.get(ImportRun, run_id)
            if run.status != "IMPORTING":
                return run.status  # sent twice
            path = tmp / "export.xml"
            _fetch(run.file_key, path)
            return (await import_run(db, run_id, path)).status
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        await engine.dispose()


async def _dry_run(run_id: uuid.UUID) -> str:
    from app.models.ojs_import import ImportRun
    from app.ojs_import.planner import dry_run as plan_run

    engine = create_async_engine(settings.database_url)
    tmp = Path(tempfile.mkdtemp(prefix="ojs-export-"))
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            run = await db.get(ImportRun, run_id)
            if run.status != "PARSING":
                return run.status  # sent twice
            path = tmp / "export.xml"
            _fetch(run.file_key, path)
            return (await plan_run(db, run_id, path)).status
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        await engine.dispose()


@celery_app.task(name="app.workers.import_tasks.dry_run")
def dry_run(run_id: str) -> str:
    return asyncio.run(_dry_run(uuid.UUID(run_id)))


@celery_app.task(name="app.workers.import_tasks.run_import")
def run_import(run_id: str) -> str:
    return asyncio.run(_run(uuid.UUID(run_id)))
