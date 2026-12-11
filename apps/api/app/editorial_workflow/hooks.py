"""
What `editorial-workflow` plugs into other modules, registered on import
(from app.events, so the API and the worker both have them):

- files: who sees what (decision 2). EICs and managers see all of the
  journal's manuscripts; associate editors only those they are assigned to.
  The submissions staff list applies the same rule.
"""

from __future__ import annotations

import uuid

from sqlalchemy import ColumnElement, exists, false, true

from app.files.access import register_staff_visibility
from app.models.editor_assignment import EditorAssignment
from app.models.journal_membership import RoleEnum
from app.models.manuscript import Manuscript


def _visible(user_id: uuid.UUID, roles: frozenset[RoleEnum]) -> ColumnElement[bool]:
    if roles & {RoleEnum.EDITOR_IN_CHIEF, RoleEnum.JOURNAL_MANAGER}:
        return true()
    if RoleEnum.ASSOCIATE_EDITOR in roles:
        return exists().where(
            EditorAssignment.manuscript_id == Manuscript.id,
            EditorAssignment.user_id == user_id,
            EditorAssignment.removed_at.is_(None),
        )
    return false()


register_staff_visibility(_visible)
