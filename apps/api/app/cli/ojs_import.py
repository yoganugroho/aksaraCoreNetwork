"""
Import an OJS native XML export from the server (SPEC-ojs-import R1; tasks
ojs-import OI8), for files too big to upload. The same two steps as the web:
a dry run first, then a confirm. Runs here, not on the worker.

    python -m app.cli.ojs_import --journal SHORT --file PATH --as EMAIL \\
        [--ojs-base-url https://old.example.org/index.php/SHORT] [--fills FILLS.json]
    python -m app.cli.ojs_import --journal SHORT --confirm RUN_ID --as EMAIL

`--as` names a manager of the journal (plan decision 2): the run and its
events are theirs. Prints the run as JSON; exits 2 with a message on stderr
when something is refused.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import _platform_and_journal_roles
from app.models.journal import Journal
from app.models.journal_membership import RoleEnum
from app.models.ojs_import import ImportRun
from app.models.user import User


class RefusedError(Exception):
    pass


async def _manager(
    db: AsyncSession, short_name: str, email: str
) -> tuple[Journal, User]:
    journal = await db.scalar(select(Journal).where(Journal.short_name == short_name))
    if journal is None:
        raise RefusedError(f"No journal with the short name {short_name!r}.")
    user = await db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        raise RefusedError(f"No user with the email {email!r}.")
    platform, roles = await _platform_and_journal_roles(db, user.id, journal.id)
    if RoleEnum.SUPER_ADMIN not in platform and RoleEnum.JOURNAL_MANAGER not in roles:
        raise RefusedError(f"{email} isn't a manager of {short_name}.")
    return journal, user


def _view(run: ImportRun, *keys: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(run.id),
        "status": run.status,
        "ojs_version": run.ojs_version,
    }
    for k in keys:
        if k in (run.report or {}):
            out[k] = run.report[k]
    return out


async def _dry_run(
    db, journal, user, path: Path, base: str | None, fills_path: Path | None
) -> dict[str, Any]:
    from pydantic import ValidationError

    from app.ojs_import import planner, runs
    from app.ojs_import.fills import stamped
    from app.schemas.ojs_import import FillsIn

    if not path.is_file():
        raise RefusedError(f"No file at {path}.")
    body = None
    if fills_path is not None:
        try:
            body = FillsIn(**json.loads(fills_path.read_text()))
        except (OSError, ValueError, ValidationError) as exc:
            raise RefusedError(f"The fills file can't be used: {exc}")
    run = await runs.start(db, journal.id, user, path, base)
    if body is not None:
        run.fills = stamped(body, run.fills or {}, user)
        await db.commit()
    run = await planner.dry_run(db, run.id, path)
    out = _view(run)
    out["report"] = run.report
    return out


async def _confirm(db, journal, user, run_id: uuid.UUID) -> dict[str, Any]:
    from app.ojs_import import runner
    from app.workers.import_tasks import _fetch

    run = await runner.confirm(db, journal.id, run_id, user)
    tmp = Path(tempfile.mkdtemp(prefix="ojs-export-"))
    try:
        path = tmp / "export.xml"
        _fetch(run.file_key, path)
        run = await runner.run_import(db, run_id, path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return _view(run, "result", "check", "failure", "dois")


async def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Import an OJS native XML export: a dry run, then --confirm."
    )
    parser.add_argument("--journal", required=True, help="the journal's short name")
    parser.add_argument("--as", dest="email", required=True, help="a manager's email")
    step = parser.add_mutually_exclusive_group(required=True)
    step.add_argument("--file", type=Path, help="the export to dry-run")
    step.add_argument("--confirm", type=uuid.UUID, metavar="RUN_ID")
    parser.add_argument("--ojs-base-url", help="the old OJS journal's address")
    parser.add_argument(
        "--fills", type=Path, help="a JSON file of fills for the dry run (R8)"
    )
    args = parser.parse_args(argv)

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.core.config import settings

    engine = create_async_engine(settings.database_url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            journal, user = await _manager(db, args.journal, args.email)
            if args.file is not None:
                out = await _dry_run(
                    db, journal, user, args.file, args.ojs_base_url, args.fills
                )
            else:
                out = await _confirm(db, journal, user, args.confirm)
    except RefusedError as exc:
        print(exc, file=sys.stderr)
        return 2
    except HTTPException as exc:
        detail = (
            exc.detail.get("detail") if isinstance(exc.detail, dict) else exc.detail
        )
        print(detail, file=sys.stderr)
        return 2
    finally:
        await engine.dispose()
    print(json.dumps(out, indent=2, default=str))
    return 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(run(argv))


if __name__ == "__main__":
    sys.exit(main())
