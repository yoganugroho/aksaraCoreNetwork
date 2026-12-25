"""
Starting, listing and reading import runs (tasks/ojs-import OI8,
SPEC-ojs-import R1). Shared by the API and the command line.

An export is taken to a temp file in chunks (never whole in memory), then
sent to object storage from there; the run starts in PARSING and the dry
run (OI4) takes it to READY.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.errors import problem
from app.models.ojs_import import ImportRun
from app.models.user import User
from app.services.task_queue import enqueue

MAX_UPLOAD = 1024 * 1024 * 1024  # 1 GB (R1); bigger exports use the CLI


async def save_upload(chunks: AsyncIterator[bytes], into: Path) -> int:
    """Writes the body to `into`, refusing it past MAX_UPLOAD (413) or empty
    (422). Returns the size."""
    size = 0
    with into.open("wb") as out:
        async for chunk in chunks:
            size += len(chunk)
            if size > MAX_UPLOAD:
                raise problem(
                    413,
                    "too-large",
                    "Too Large",
                    "Exports over 1 GB are imported from the command line",
                )
            out.write(chunk)
    if size == 0:
        raise problem(422, "validation", "Invalid Request", "The upload is empty")
    return size


def _base_url(value: str | None) -> str | None:
    value = (value or "").strip() or None
    if value is not None and not value.startswith(("https://", "http://")):
        raise problem(
            422,
            "validation",
            "Invalid Request",
            "The old OJS address starts with https:// or http://",
            {"ojs_base_url": "Not a web address"},
        )
    return value


def queue_dry_run(db: AsyncSession, run_id: uuid.UUID) -> None:
    from app.workers.import_tasks import dry_run

    enqueue(db, dry_run, str(run_id))


async def start(
    db: AsyncSession,
    journal_id: uuid.UUID,
    user: User,
    path: Path,
    ojs_base_url: str | None = None,
    *,
    queue: bool = False,
) -> ImportRun:
    """Stores the export and creates its run in PARSING. Commits. `queue` the
    dry run too, for the worker; the command line runs it itself."""
    from app.ojs_import.fills import carried
    from app.services.storage_service import StorageService

    base = _base_url(ojs_base_url)
    run_id = uuid.uuid4()
    key = f"journals/{journal_id}/imports/{run_id}.xml"
    with path.open("rb") as f:
        await run_in_threadpool(StorageService().upload, key, f, "application/xml")
    run = ImportRun(
        id=run_id,
        journal_id=journal_id,
        file_key=key,
        created_by=user.id,
        report={"ojs_base_url": base},
        fills=await carried(db, journal_id),
    )
    db.add(run)
    if queue:
        queue_dry_run(db, run_id)
    await db.commit()
    await db.refresh(run)
    return run


async def list_runs(db: AsyncSession, journal_id: uuid.UUID) -> list[ImportRun]:
    found = await db.execute(
        select(ImportRun)
        .where(ImportRun.journal_id == journal_id)
        .order_by(ImportRun.created_at.desc(), ImportRun.id)
    )
    return list(found.scalars())


async def get_run(
    db: AsyncSession, journal_id: uuid.UUID, run_id: uuid.UUID
) -> ImportRun:
    run = await db.get(ImportRun, run_id)
    if run is None or run.journal_id != journal_id:
        raise problem(404, "not-found", "Not Found", "No such import run")
    return run


def summary(run: ImportRun) -> dict[str, Any]:
    """The few report numbers a list shows."""
    report = run.report or {}
    return {
        **(report.get("summary") or {}),
        **({"check": report["check"]["with_differences"]} if "check" in report else {}),
        **({"error": report["error"]} if "error" in report else {}),
    }
