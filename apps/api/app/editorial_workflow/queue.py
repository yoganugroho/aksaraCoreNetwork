"""
The staff queue (SPEC-editorial-workflow R5, task W4): a journal's
manuscripts grouped by what needs doing, with R2 visibility applied through
the submissions staff scope. Oldest change first in each group.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import JournalAccess
from app.models.editor_assignment import EditorAssignment
from app.models.journal_membership import RoleEnum
from app.models.manuscript import EditorialState as State
from app.models.manuscript import Manuscript
from app.models.user import User
from app.submissions import views

GROUPS = (
    "needs_editor",
    "desk_review",
    "under_review",
    "awaiting_decision",
    "with_author",
)
_GROUP_OF = {
    State.DESK_REVIEW: "desk_review",
    State.UNDER_REVIEW: "under_review",
    State.AWAITING_DECISION: "awaiting_decision",
    State.RETURNED_TO_AUTHOR: "with_author",
    State.REVISION_REQUESTED: "with_author",
}


def mine_by_default(access: JournalAccess) -> bool:
    """'Mine' is the default for associate editors (R5)."""
    return not access.is_platform_admin and not access.roles & {
        RoleEnum.EDITOR_IN_CHIEF,
        RoleEnum.JOURNAL_MANAGER,
    }


async def queue(
    db: AsyncSession, access: JournalAccess, editor_id: uuid.UUID | None
) -> dict[str, list[dict[str, Any]]]:
    query = select(Manuscript.id).where(
        views.staff_scope(access),
        Manuscript.editorial_state.in_(
            [State.SUBMITTED.value, *(s.value for s in _GROUP_OF)]
        ),
    )
    if editor_id is not None:
        query = query.where(
            exists().where(
                EditorAssignment.manuscript_id == Manuscript.id,
                EditorAssignment.user_id == editor_id,
                EditorAssignment.removed_at.is_(None),
            )
        )
    ids = list((await db.execute(query)).scalars())

    found = await db.execute(
        select(EditorAssignment.manuscript_id, User)
        .join(User, User.id == EditorAssignment.user_id)
        .where(
            EditorAssignment.manuscript_id.in_(ids),
            EditorAssignment.is_lead.is_(True),
            EditorAssignment.removed_at.is_(None),
        )
    )
    leads = dict(found.tuples().all())
    out: dict[str, list[dict[str, Any]]] = {g: [] for g in GROUPS}
    for row in sorted(await views.rows_for(db, ids), key=lambda r: r["updated_at"]):
        lead = leads.get(row["id"])
        state = State(row["editorial_state"])
        group = _GROUP_OF.get(state) or (
            "desk_review" if lead else "needs_editor"
        )  # SUBMITTED with a lead moves on at once; keep it visible anyway
        out[group].append(
            {
                **row,
                "lead_editor_id": lead.id if lead else None,
                "lead_editor_name": lead.full_name if lead else None,
            }
        )
    return out
