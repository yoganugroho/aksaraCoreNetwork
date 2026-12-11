"""
Who may download what (SPEC-files R5), kept as data.

A viewer's role on a manuscript comes from resolvers that stage modules
register, tried in order. This module registers AUTHOR (the owner, checked
first, so a staff member's own manuscript gets the author column) and STAFF
(a staff membership in the manuscript's journal). `peer-review` adds
REVIEWER and its cells. No role, or no rule for the file's stage: no access,
which the API answers with 404.
"""

from __future__ import annotations

import enum
import uuid
from collections.abc import Awaitable, Callable
from datetime import timedelta

from sqlalchemy import ColumnElement, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import STAFF_ROLES
from app.models.file import AnonStatus, File, FileStage
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.user import User

DOWNLOAD_TTL = timedelta(minutes=5)


class ViewerRole(str, enum.Enum):
    AUTHOR = "AUTHOR"
    STAFF = "STAFF"
    REVIEWER = "REVIEWER"


Resolver = Callable[[AsyncSession, User, Manuscript], Awaitable[ViewerRole | None]]
Rule = Callable[[AsyncSession, File, Manuscript, User], Awaitable[bool]]

_RESOLVERS: list[Resolver] = []


def register_viewer_role(resolver: Resolver, *, before_staff: bool = False) -> Resolver:
    """Add a resolver. `before_staff`: an author-side role that must win over
    a staff membership (domain-model path 9), e.g. a linked contributor."""
    if before_staff:
        _RESOLVERS.insert(_RESOLVERS.index(_staff), resolver)
    else:
        _RESOLVERS.append(resolver)
    return resolver


@register_viewer_role
async def _author(db: AsyncSession, user: User, m: Manuscript) -> ViewerRole | None:
    # Contributors join this column with `submissions`.
    return ViewerRole.AUTHOR if m.owner_id == user.id else None


# Which of a journal's manuscripts a staff member sees, as a filter on
# Manuscript, from their staff roles in that journal. All of them until
# editorial-workflow registers its rule (SPEC-editorial-workflow R2).
StaffVisibility = Callable[[uuid.UUID, frozenset[RoleEnum]], ColumnElement[bool]]


def _all_staff(user_id: uuid.UUID, roles: frozenset[RoleEnum]) -> ColumnElement[bool]:
    return true()


_staff_visibility: list[StaffVisibility] = [_all_staff]


def register_staff_visibility(fn: StaffVisibility) -> StaffVisibility:
    _staff_visibility[0] = fn
    return fn


def staff_visibility(
    user_id: uuid.UUID, roles: frozenset[RoleEnum]
) -> ColumnElement[bool]:
    return _staff_visibility[0](user_id, roles)


@register_viewer_role
async def _staff(db: AsyncSession, user: User, m: Manuscript) -> ViewerRole | None:
    if m.journal_id is None:
        return None
    found = await db.execute(
        select(JournalMembership.role).where(
            JournalMembership.user_id == user.id,
            JournalMembership.journal_id == m.journal_id,
            JournalMembership.role.in_(STAFF_ROLES),
        )
    )
    roles = frozenset(found.scalars())
    if not roles:
        return None
    visible = await db.execute(
        select(Manuscript.id)
        .where(Manuscript.id == m.id, staff_visibility(user.id, roles))
        .limit(1)
    )
    return ViewerRole.STAFF if visible.first() else None


async def viewer_role(db: AsyncSession, user: User, m: Manuscript) -> ViewerRole | None:
    for resolver in _RESOLVERS:
        role = await resolver(db, user, m)
        if role is not None:
            return role
    return None


async def _always(db: AsyncSession, f: File, m: Manuscript, user: User) -> bool:
    return True


async def _review_copy_ready(
    db: AsyncSession, f: File, m: Manuscript, user: User
) -> bool:
    # A PENDING copy has no object yet and a FAILED one never will (R4).
    return f.anon_status not in (AnonStatus.PENDING, AnonStatus.FAILED)


# Supplied by `decisions` (M1-11): has a decision that includes this file
# been sent to the author? Until it registers one, the answer is no, so
# authors get no review or decision attachments.
DecisionSent = Callable[[AsyncSession, File], Awaitable[bool]]
_decision_sent_check: DecisionSent | None = None


def register_decision_sent(check: DecisionSent) -> DecisionSent:
    global _decision_sent_check
    if _decision_sent_check is not None:
        raise ValueError("a decision-sent check is already registered")
    _decision_sent_check = check
    return check


async def _decision_sent(db: AsyncSession, f: File, m: Manuscript, user: User) -> bool:
    return _decision_sent_check is not None and await _decision_sent_check(db, f)


async def _author_attachment_copy(
    db: AsyncSession, f: File, m: Manuscript, user: User
) -> bool:
    """Authors get the stripped copy of a reviewer's attachment, never the
    upload itself, once a decision that includes the review is sent.
    `decisions` is asked about the reviewer's upload the copy came from."""
    if f.derived_from_id is None or f.anon_status != AnonStatus.CLEAN:
        return False
    upload = await db.get(File, f.derived_from_id)
    return await _decision_sent(db, upload, m, user)


ACCESS: dict[FileStage, dict[ViewerRole, Rule]] = {
    FileStage.SUBMISSION: {ViewerRole.AUTHOR: _always, ViewerRole.STAFF: _always},
    FileStage.SUPPLEMENT: {ViewerRole.AUTHOR: _always, ViewerRole.STAFF: _always},
    FileStage.REVIEW_COPY: {
        ViewerRole.AUTHOR: _review_copy_ready,
        ViewerRole.STAFF: _review_copy_ready,
    },
    FileStage.REVIEW_ATTACHMENT: {
        ViewerRole.AUTHOR: _author_attachment_copy,
        ViewerRole.STAFF: _always,
    },
    FileStage.DECISION_ATTACHMENT: {
        ViewerRole.AUTHOR: _decision_sent,
        ViewerRole.STAFF: _always,
    },
    # Production files: never reviewers (files M2 delta 4). The public galley
    # route belongs to `publishing`.
    FileStage.COPYEDIT: {ViewerRole.AUTHOR: _always, ViewerRole.STAFF: _always},
    FileStage.GALLEY: {ViewerRole.AUTHOR: _always, ViewerRole.STAFF: _always},
}


async def allowed_role(
    db: AsyncSession, user: User, f: File, m: Manuscript, role: ViewerRole | None = None
) -> ViewerRole | None:
    """The viewer's role if they may download f, else None. Pass `role` when
    it is already known (listing many files)."""
    role = role or await viewer_role(db, user, m)
    rule = ACCESS[f.stage].get(role) if role else None
    if rule is None or not await rule(db, f, m, user):
        return None
    return role
