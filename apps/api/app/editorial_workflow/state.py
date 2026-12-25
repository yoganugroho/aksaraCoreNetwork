"""
`transition()`: the only code that changes `editorial_state`
(SPEC-editorial-workflow R1). It looks the move up in the table, checks the
actor's role on this manuscript, sets the state and emits the row's event, all
in the caller's transaction.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import problem
from app.editorial_workflow.transitions import FINAL_STATES, ROWS, Role, Row
from app.events import Actor, emit
from app.models.contributor import Contributor
from app.models.domain_event import ActorType
from app.models.editor_assignment import EditorAssignment
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import EditorialState, Manuscript
from app.models.user import User

__all__ = ["FINAL_STATES", "transition"]

MEMBERSHIP_ROLES = {
    RoleEnum.EDITOR_IN_CHIEF: Role.EIC,
    RoleEnum.JOURNAL_MANAGER: Role.MANAGER,
}


async def is_handling_editor(
    db: AsyncSession, m: Manuscript, user_id: uuid.UUID
) -> bool:
    """An active assignment on this manuscript (R2)."""
    found = await db.execute(
        select(EditorAssignment.id)
        .where(
            EditorAssignment.manuscript_id == m.id,
            EditorAssignment.user_id == user_id,
            EditorAssignment.removed_at.is_(None),
        )
        .limit(1)
    )
    return found.first() is not None


async def is_author(db: AsyncSession, m: Manuscript, user_id: uuid.UUID) -> bool:
    if m.owner_id == user_id:
        return True
    found = await db.execute(
        select(Contributor.id)
        .where(Contributor.manuscript_id == m.id, Contributor.user_id == user_id)
        .limit(1)
    )
    return found.first() is not None


async def editors_to_tell(
    db: AsyncSession, m: Manuscript, also: uuid.UUID | None = None
) -> list[User]:
    """Who gets an editors' notice about this manuscript: its active editors,
    plus `also`. Never one of its authors (domain-model path 9)."""
    assigned = select(EditorAssignment.user_id).where(
        EditorAssignment.manuscript_id == m.id,
        EditorAssignment.removed_at.is_(None),
    )
    found = await db.execute(
        select(User)
        .where(or_(User.id.in_(assigned), User.id == also))
        .order_by(User.id)
    )
    return [u for u in found.scalars().all() if not await is_author(db, m, u.id)]


async def is_corresponding_author(
    db: AsyncSession, m: Manuscript, user_id: uuid.UUID
) -> bool:
    """A linked contributor flagged corresponding author (M2 delta 1)."""
    found = await db.execute(
        select(Contributor.id)
        .where(
            Contributor.manuscript_id == m.id,
            Contributor.user_id == user_id,
            Contributor.is_corresponding.is_(True),
        )
        .limit(1)
    )
    return found.first() is not None


async def _staff_roles(
    db: AsyncSession, m: Manuscript, user_id: uuid.UUID
) -> set[Role]:
    found = await db.execute(
        select(JournalMembership.role).where(
            JournalMembership.user_id == user_id,
            JournalMembership.journal_id == m.journal_id,
            JournalMembership.role.in_(list(MEMBERSHIP_ROLES)),
        )
    )
    roles = {MEMBERSHIP_ROLES[r] for r in found.scalars()}
    if await is_handling_editor(db, m, user_id):
        roles.add(Role.HANDLING_EDITOR)
    return roles


async def _may(
    db: AsyncSession, m: Manuscript, actor: Actor, allowed: frozenset[Role]
) -> bool:
    if actor.type is not ActorType.USER or actor.id is None:
        return False
    if Role.SUBMITTER in allowed and m.owner_id == actor.id:
        return True
    if Role.CORRESPONDING_AUTHOR in allowed and await is_corresponding_author(
        db, m, actor.id
    ):
        return True
    staff = allowed - {Role.SUBMITTER, Role.CORRESPONDING_AUTHOR}
    # Domain-model path 9: an author never acts as staff on their own paper.
    if not staff or await is_author(db, m, actor.id):
        return False
    return bool(staff & await _staff_roles(db, m, actor.id))


async def transition(
    db: AsyncSession,
    m: Manuscript,
    to: EditorialState,
    actor: Actor,
    payload: dict[str, Any],
) -> None:
    # The caller may have loaded `m` before someone else moved it: lock it and
    # check the state as it is now. Flush first, or the caller's changes are lost.
    await db.flush()
    await db.refresh(m, ["editorial_state"], with_for_update=True)
    current = EditorialState(m.editorial_state)
    row = ROWS.get((current, to))
    if row is None or not await _may(db, m, actor, row.roles):
        raise problem(
            409,
            "invalid-transition",
            "Invalid Transition",
            f"A manuscript in {current.value} can't move to {to.value}",
        )
    _move(db, m, row, actor, payload)
    if current in _BACK_TO_DESK and await _has_lead(db, m):
        # R1: a resubmission that already has a handling editor goes straight
        # on to desk review, with the system as actor.
        row = ROWS[(EditorialState.SUBMITTED, EditorialState.DESK_REVIEW)]
        _move(db, m, row, Actor.system(), {})


_BACK_TO_DESK = frozenset(
    {EditorialState.RETURNED_TO_AUTHOR, EditorialState.REVISION_REQUESTED}
)


def _move(
    db: AsyncSession, m: Manuscript, row: Row, actor: Actor, payload: dict[str, Any]
) -> None:
    m.editorial_state = row.to_state.value
    if row.emits:
        emit(
            db,
            row.event,
            actor=actor,
            journal_id=m.journal_id,
            manuscript_id=m.id,
            payload=payload,
        )


async def _has_lead(db: AsyncSession, m: Manuscript) -> bool:
    found = await db.execute(
        select(EditorAssignment.id)
        .where(
            EditorAssignment.manuscript_id == m.id,
            EditorAssignment.is_lead.is_(True),
            EditorAssignment.removed_at.is_(None),
        )
        .limit(1)
    )
    return found.first() is not None
