"""
Who is told at each turn of production (SPEC-production R5; task T5).

"The author" is the submitter and every corresponding author with an
account; "the editor" is every active handling editor plus whoever sent the
round or asked for the proof. Nobody who is an author of the manuscript gets
an editor's notice (domain-model path 9). No production notice goes to a
reviewer, and none carries reviewer fields.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.editorial_workflow.state import is_author
from app.models.contributor import Contributor
from app.models.editor_assignment import EditorAssignment
from app.models.manuscript import Manuscript
from app.models.user import User
from app.notifications.types import NotificationType
from app.services.notification_service import notify
from app.submissions import views


async def _fields(db: AsyncSession, m: Manuscript) -> dict[str, str]:
    [row] = await views.rows_for(db, [m.id])
    return {
        "title": row["title"] or "",
        "number": row["display_number"] or "",
        "journal_name": row["journal_name"],
    }


async def _users(db: AsyncSession, ids: set[uuid.UUID]) -> list[User]:
    if not ids:
        return []
    found = await db.execute(select(User).where(User.id.in_(ids)).order_by(User.id))
    return list(found.scalars())


async def authors(db: AsyncSession, m: Manuscript) -> list[User]:
    corresponding = await db.execute(
        select(Contributor.user_id).where(
            Contributor.manuscript_id == m.id,
            Contributor.is_corresponding.is_(True),
            Contributor.user_id.is_not(None),
        )
    )
    return await _users(db, {m.owner_id, *corresponding.scalars()})


async def editors(
    db: AsyncSession, m: Manuscript, also: uuid.UUID | None = None
) -> list[User]:
    assigned = await db.execute(
        select(EditorAssignment.user_id).where(
            EditorAssignment.manuscript_id == m.id,
            EditorAssignment.removed_at.is_(None),
        )
    )
    ids = set(assigned.scalars()) | ({also} if also else set())
    return [u for u in await _users(db, ids) if not await is_author(db, m, u.id)]


async def tell_authors(
    db: AsyncSession, m: Manuscript, type_: NotificationType, **extra: Any
) -> None:
    fields = await _fields(db, m)
    for user in await authors(db, m):
        await notify(
            db,
            type=type_,
            recipient=user,
            context={"name": user.full_name, **fields, **extra},
            journal_id=m.journal_id,
            link_path=f"/dashboard/submissions/{m.id}",
        )


async def tell_editors(
    db: AsyncSession,
    m: Manuscript,
    type_: NotificationType,
    also: uuid.UUID | None = None,
    **extra: Any,
) -> None:
    fields = await _fields(db, m)
    for user in await editors(db, m, also):
        await notify(
            db,
            type=type_,
            recipient=user,
            context={"name": user.full_name, **fields, **extra},
            journal_id=m.journal_id,
            link_path=f"/dashboard/journals/{m.journal_id}/submissions/{m.id}",
        )
