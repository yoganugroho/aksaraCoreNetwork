"""
Who may act on a manuscript. A module describes its step as a
`ManuscriptAction` and calls `act_on`, which finds the manuscript, locks it
and checks the person's roles and the state. `visible` is for staff pages that
only need the manuscript to be on the person's list.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import JournalAccess
from app.core.errors import problem
from app.core.permissions import STAFF_ROLES
from app.editorial_workflow.state import (
    MEMBERSHIP_ROLES,
    is_author,
    is_corresponding_author,
    is_handling_editor,
)
from app.editorial_workflow.transitions import Role
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import EditorialState, Manuscript
from app.models.user import User
from app.submissions import views

EDITORS = frozenset({Role.HANDLING_EDITOR, Role.EIC})
_AUTHORS = frozenset({Role.SUBMITTER, Role.CORRESPONDING_AUTHOR})


@dataclass(frozen=True)
class ManuscriptAction:
    # Who may take it: authors' roles or staff roles, not a mix of both
    roles: frozenset[Role]
    # The 403 for people who know the manuscript but may not do this.
    # None: they get the same 404 as everyone else.
    refusal: str | None
    # The states it can be taken in, and the 409 outside them; {state} is
    # filled in. None: any state, or the caller checks.
    states: frozenset[EditorialState] | None = None
    wrong_state: str = ""


def _not_found():
    return problem(404, "not-found", "Not Found", "No such manuscript")


async def journal_roles(
    db: AsyncSession, user_id: uuid.UUID, journal_id: uuid.UUID
) -> frozenset[RoleEnum]:
    found = await db.execute(
        select(JournalMembership.role).where(
            JournalMembership.user_id == user_id,
            JournalMembership.journal_id == journal_id,
        )
    )
    return frozenset(found.scalars())


async def visible(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, *, lock: bool = False
) -> tuple[Manuscript, frozenset[RoleEnum]]:
    """The manuscript as the submissions staff list sees it for this user,
    or 404: no staff role, an author of it, a draft, or (associate editor)
    not assigned."""
    m = await db.get(Manuscript, manuscript_id)
    roles = (
        await journal_roles(db, user.id, m.journal_id)
        if m is not None and m.journal_id
        else frozenset()
    )
    if roles & STAFF_ROLES:
        journal = await db.get(Journal, m.journal_id)
        access = JournalAccess(user, journal, roles, is_platform_admin=False)
        query = select(Manuscript).where(
            Manuscript.id == manuscript_id, views.staff_scope(access)
        )
        if lock:
            # Without populate_existing the row loaded above keeps its old values
            query = query.with_for_update().execution_options(populate_existing=True)
        found = (await db.execute(query)).scalar_one_or_none()
        if found is not None:
            return found, roles
    raise _not_found()


async def staff_roles(
    db: AsyncSession, m: Manuscript, user: User, roles: frozenset[RoleEnum]
) -> frozenset[Role]:
    """`roles` are the person's journal roles, from `visible`."""
    mine = {MEMBERSHIP_ROLES[r] for r in roles if r in MEMBERSHIP_ROLES}
    if await is_handling_editor(db, m, user.id):
        mine.add(Role.HANDLING_EDITOR)
    return frozenset(mine)


async def author_roles(db: AsyncSession, m: Manuscript, user: User) -> frozenset[Role]:
    mine = set()
    if m.owner_id == user.id:
        mine.add(Role.SUBMITTER)
    if await is_corresponding_author(db, m, user.id):
        mine.add(Role.CORRESPONDING_AUTHOR)
    return frozenset(mine)


async def _sees(db: AsyncSession, m: Manuscript, user: User) -> bool:
    """An author of the manuscript, or staff with it on their list."""
    if await is_author(db, m, user.id):
        return True
    try:
        await visible(db, m.id, user)
    except HTTPException:
        return False
    return True


async def act_on(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    user: User,
    action: ManuscriptAction,
    *,
    lock: bool = True,
) -> tuple[Manuscript, frozenset[Role]]:
    """The manuscript, locked until the caller commits, and which of the
    action's roles the person has. `lock=False` is for reading.

    404 if they may not know it exists, 403 if they may not do this, 409 if
    not in this state. Lock before any other row, or two people can block each
    other: `transition` locks the manuscript too."""
    if action.roles <= _AUTHORS:
        m = await db.get(
            Manuscript, manuscript_id, with_for_update=lock, populate_existing=lock
        )
        if m is None or m.journal_id is None:
            raise _not_found()
        mine = await author_roles(db, m, user) & action.roles
        if not mine and (action.refusal is None or not await _sees(db, m, user)):
            raise _not_found()
    else:
        m, roles = await visible(db, manuscript_id, user, lock=lock)
        mine = await staff_roles(db, m, user, roles) & action.roles
    if not mine:
        raise problem(403, "forbidden", "Forbidden", action.refusal)
    if action.states and EditorialState(m.editorial_state) not in action.states:
        raise problem(
            409,
            "invalid-state",
            "Invalid State",
            action.wrong_state.format(state=m.editorial_state),
        )
    return m, mine
