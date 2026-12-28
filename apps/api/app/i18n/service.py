"""
Installing and serving language packs (tasks/web-i18n L3). A super admin
installs a pack (the API or `python -m app.cli.language_pack`); anyone can
read the installed ones, which the web app fetches to render pages.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.i18n.packs import CheckedPack, PackError, check
from app.models.language_pack import LanguagePack
from app.models.user import User

MAX_PACK = 2 * 1024 * 1024  # bytes; the English messages are a small part of that
# The packs that come with the app: copies of language-packs/ (`make sync-messages`)
BUNDLED = Path(__file__).with_name("bundled")


def refused(error: PackError) -> HTTPException:
    """422 with one entry per problem, keyed by the message it concerns."""
    errors = []
    for p in error.problems:
        key, sep, rest = p.partition(": ")
        errors.append(
            {"field": key if sep and " " not in key else "pack", "message": p}
        )
    return HTTPException(
        status_code=422,
        detail={
            "type": "https://aksara.science/errors/language-pack",
            "title": "Pack Refused",
            "status": 422,
            "detail": f"The pack can't be installed: {len(errors)} problem(s).",
            "errors": errors,
        },
    )


async def read_body(chunks: AsyncIterator[bytes]) -> bytes:
    body = b""
    async for chunk in chunks:
        body += chunk
        if len(body) > MAX_PACK:
            raise HTTPException(status_code=413, detail="A pack is at most 2 MB.")
    return body


async def install(
    db: AsyncSession, pack: Any, user_id: uuid.UUID | None
) -> tuple[LanguagePack, CheckedPack]:
    """Checks and installs (or replaces) a pack. Commits. PackError if refused."""
    checked = check(pack)
    row = await db.get(LanguagePack, checked.locale)
    if row is None:
        row = LanguagePack(locale=checked.locale)
        db.add(row)
    row.name, row.version, row.messages = (
        checked.name,
        checked.version,
        checked.messages,
    )
    row.translated, row.total = checked.translated, checked.total
    row.installed_by, row.installed_at = user_id, datetime.now(UTC)
    await db.commit()
    await db.refresh(row)
    return row, checked


def _version(text: str) -> list[int]:
    return [int(n) for n in re.findall(r"\d+", text)]


async def install_bundled(db: AsyncSession) -> list[LanguagePack]:
    """
    Installs the app's own packs on a new install, and updates installed ones
    that are older; the packs it changed. On an install in use (it has users),
    a missing pack was removed or never wanted, so it stays out.
    """
    new_install = await db.scalar(select(User.id).limit(1)) is None
    changed = []
    for path in sorted(BUNDLED.glob("*.json")):
        pack = json.loads(path.read_text(encoding="utf-8"))
        row = await db.get(LanguagePack, pack["locale"])
        if row is None:
            wanted = new_install
        else:
            wanted = _version(row.version) < _version(pack["version"])
        if wanted:
            changed.append((await install(db, pack, None))[0])
    return changed


async def installed(db: AsyncSession) -> list[LanguagePack]:
    return list(
        (await db.execute(select(LanguagePack).order_by(LanguagePack.locale))).scalars()
    )


async def remove(db: AsyncSession, locale: str) -> bool:
    row = await db.get(LanguagePack, locale)
    if row is None:
        return False
    await db.delete(row)
    await db.commit()
    return True
