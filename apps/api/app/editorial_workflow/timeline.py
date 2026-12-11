"""
The manuscript timeline (SPEC-editorial-workflow R5, task W4): a thin layer
over `events.read_timeline`, with the view taken from `files.viewer_role`.
A staff member who is an author of the manuscript gets the author view,
because the author resolvers come first (domain-model path 9).

Reviewers: no resolver returns REVIEWER until peer-review, which adds the
reviewer view and the reviewer aliases for the author view here.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import STAFF_ROLES
from app.events.read import AuthorView, StaffView, read_timeline
from app.files.access import ViewerRole, viewer_role
from app.models.contributor import Contributor
from app.models.journal_membership import JournalMembership
from app.models.manuscript import Manuscript
from app.models.user import User
from app.submissions.service import problem


async def _ids(db: AsyncSession, query) -> frozenset[uuid.UUID]:
    return frozenset((await db.execute(query)).scalars())


async def timeline(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> tuple[ViewerRole, list[Any]]:
    m = await db.get(Manuscript, manuscript_id)
    role = m and await viewer_role(db, user, m)
    if role == ViewerRole.STAFF:
        return role, await read_timeline(db, m.id, StaffView())
    if role == ViewerRole.AUTHOR:
        staff = await _ids(
            db,
            select(JournalMembership.user_id).where(
                JournalMembership.journal_id == m.journal_id,
                JournalMembership.role.in_(STAFF_ROLES),
            ),
        )
        linked = await _ids(
            db,
            select(Contributor.user_id).where(
                Contributor.manuscript_id == m.id, Contributor.user_id.is_not(None)
            ),
        )
        authors = linked | {m.owner_id}
        view = AuthorView(staff_ids=staff - authors, author_ids=authors)
        return role, await read_timeline(db, m.id, view)
    raise problem(404, "not-found", "Not Found", "No such manuscript")
