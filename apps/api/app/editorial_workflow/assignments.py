"""
Handling editors (SPEC-editorial-workflow R2, task W2).

An EIC or manager assigns an associate editor or EIC of the journal. The
first one is the lead, and assigning a lead to a `SUBMITTED` manuscript
starts desk review. More can be added, the lead changed, and editors removed
while one stays. Associate editors see only manuscripts they are assigned to
(decision 2): the rule is registered with `files.access` in hooks.py.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import JournalAccess
from app.core.permissions import STAFF_ROLES
from app.editorial_workflow import events as ew
from app.editorial_workflow.state import is_author, transition
from app.editorial_workflow.transitions import FINAL_STATES
from app.events import Actor, emit
from app.models.editor_assignment import EditorAssignment
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import EditorialState, Manuscript
from app.models.user import User
from app.notifications.types import NotificationType
from app.services.notification_service import notify
from app.submissions import views
from app.submissions.service import problem

MANAGERS = frozenset({RoleEnum.EDITOR_IN_CHIEF, RoleEnum.JOURNAL_MANAGER})
ASSIGNABLE = frozenset({RoleEnum.EDITOR_IN_CHIEF, RoleEnum.ASSOCIATE_EDITOR})


@dataclass
class Editor:
    user_id: uuid.UUID
    full_name: str
    email: str
    is_lead: bool
    assigned_at: datetime


async def _roles(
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
        await _roles(db, user.id, m.journal_id)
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
            query = query.with_for_update()
        found = (await db.execute(query)).scalar_one_or_none()
        if found is not None:
            return found, roles
    raise problem(404, "not-found", "Not Found", "No such manuscript")


async def _managed(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> Manuscript:
    m, roles = await visible(db, manuscript_id, user, lock=True)
    if not roles & MANAGERS:
        raise problem(
            403,
            "forbidden",
            "Forbidden",
            "Only an editor-in-chief or manager manages editors",
        )
    if EditorialState(m.editorial_state) in FINAL_STATES:
        raise problem(
            409,
            "invalid-state",
            "Invalid State",
            f"A manuscript in {m.editorial_state} has no editors to change",
        )
    return m


async def _active(db: AsyncSession, manuscript_id: uuid.UUID) -> list[EditorAssignment]:
    found = await db.execute(
        select(EditorAssignment)
        .where(
            EditorAssignment.manuscript_id == manuscript_id,
            EditorAssignment.removed_at.is_(None),
        )
        .order_by(EditorAssignment.assigned_at, EditorAssignment.id)
    )
    return list(found.scalars())


async def _editors(db: AsyncSession, manuscript_id: uuid.UUID) -> list[Editor]:
    found = await db.execute(
        select(EditorAssignment, User)
        .join(User, User.id == EditorAssignment.user_id)
        .where(
            EditorAssignment.manuscript_id == manuscript_id,
            EditorAssignment.removed_at.is_(None),
        )
        .order_by(EditorAssignment.assigned_at, EditorAssignment.id)
    )
    return [
        Editor(u.id, u.full_name, u.email, a.is_lead, a.assigned_at)
        for a, u in found.tuples()
    ]


def _emit(db: AsyncSession, m: Manuscript, user: User, type_: str, **payload) -> None:
    emit(
        db,
        type_,
        actor=Actor.user(user.id),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload=payload,
    )


async def list_editors(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> list[Editor]:
    await visible(db, manuscript_id, user)
    return await _editors(db, manuscript_id)


async def assign(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, editor_id: uuid.UUID
) -> list[Editor]:
    m = await _managed(db, manuscript_id, user)
    editor = await db.get(User, editor_id)
    if editor is None or not await _roles(db, editor_id, m.journal_id) & ASSIGNABLE:
        raise problem(
            422,
            "not-an-editor",
            "Not an Editor",
            "Only an associate editor or editor-in-chief of the journal can be assigned",
        )
    if await is_author(db, m, editor_id):
        # Domain-model path 9. Says why without naming anyone.
        raise problem(
            422,
            "editor-is-an-author",
            "Editor Is an Author",
            "An author of this manuscript can't be its editor",
        )
    active = await _active(db, m.id)
    if any(a.user_id == editor_id for a in active):
        raise problem(
            409,
            "already-assigned",
            "Already Assigned",
            "This editor is already assigned",
        )

    is_lead = not any(a.is_lead for a in active)
    db.add(
        EditorAssignment(
            manuscript_id=m.id,
            user_id=editor_id,
            is_lead=is_lead,
            assigned_by_id=user.id,
        )
    )
    await db.flush()
    if is_lead and m.editorial_state == EditorialState.SUBMITTED.value:
        await transition(db, m, EditorialState.DESK_REVIEW, Actor.user(user.id), {})
    _emit(db, m, user, ew.EDITOR_ASSIGNED, editor_id=editor_id, is_lead=is_lead)

    if editor_id != user.id:
        [row] = await views.rows_for(db, [m.id])
        await notify(
            db,
            type=NotificationType.EDITORIAL_WORKFLOW_EDITOR_ASSIGNED,
            recipient=editor,
            context={
                "name": editor.full_name,
                "title": row["title"] or "",
                "journal_name": row["journal_name"],
                "number": row["display_number"],
                "is_lead": is_lead,
            },
            journal_id=m.journal_id,
            link_path=f"/dashboard/journals/{m.journal_id}/submissions",
        )
    await db.commit()
    return await _editors(db, m.id)


async def _assignment(
    db: AsyncSession, m: Manuscript, editor_id: uuid.UUID
) -> tuple[EditorAssignment, list[EditorAssignment]]:
    active = await _active(db, m.id)
    row = next((a for a in active if a.user_id == editor_id), None)
    if row is None:
        raise problem(404, "not-assigned", "Not Assigned", "This editor isn't assigned")
    return row, active


async def _make_lead(db: AsyncSession, active: list[EditorAssignment], row) -> None:
    for a in active:
        a.is_lead = False
    await db.flush()  # one active lead at a time (partial unique index)
    row.is_lead = True
    await db.flush()


async def set_lead(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, editor_id: uuid.UUID
) -> list[Editor]:
    m = await _managed(db, manuscript_id, user)
    row, active = await _assignment(db, m, editor_id)
    if not row.is_lead:
        await _make_lead(db, active, row)
        _emit(db, m, user, ew.EDITOR_LEAD_CHANGED, editor_id=editor_id)
        await db.commit()
    return await _editors(db, m.id)


async def remove(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, editor_id: uuid.UUID
) -> list[Editor]:
    m = await _managed(db, manuscript_id, user)
    row, active = await _assignment(db, m, editor_id)
    if len(active) == 1:
        raise problem(
            409, "last-editor", "Last Editor", "A manuscript keeps at least one editor"
        )
    was_lead = row.is_lead
    row.removed_at = datetime.now(UTC)
    row.is_lead = False
    await db.flush()
    _emit(db, m, user, ew.EDITOR_REMOVED, editor_id=editor_id)
    if was_lead:
        heir = next(a for a in active if a is not row)  # the earliest assigned
        await _make_lead(db, [], heir)
        _emit(db, m, user, ew.EDITOR_LEAD_CHANGED, editor_id=heir.user_id)
    await db.commit()
    return await _editors(db, m.id)
