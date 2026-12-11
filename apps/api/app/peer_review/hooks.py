"""
What `peer-review` plugs into `files` (SPEC-files R5; SPEC-peer-review R4),
registered on import from app.events:

- the REVIEWER role: an accepted (or submitted) assignment on the manuscript
- the reviewer column of the access table: the review copy of their own
  round, once releasable; and their own review attachments

and into `ai-gateway`: the blind mode of a reviewer's round (policy rule 7).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.ai_gateway.policy import register_round_blind_mode
from app.files.access import ACCESS, ViewerRole, register_viewer_role
from app.files.review_copy import is_releasable
from app.models.file import File, FileStage
from app.models.journal import BlindMode
from app.models.manuscript import Manuscript
from app.models.review_assignment import AssignmentStatus, ReviewAssignment
from app.models.review_round import ReviewRound
from app.models.user import User

TAKEN = (AssignmentStatus.ACCEPTED.value, AssignmentStatus.SUBMITTED.value)


async def _reviewer(db: AsyncSession, user: User, m: Manuscript) -> ViewerRole | None:
    found = await db.execute(
        select(ReviewAssignment.id)
        .join(ReviewRound, ReviewRound.id == ReviewAssignment.round_id)
        .where(
            ReviewRound.manuscript_id == m.id,
            ReviewAssignment.user_id == user.id,
            ReviewAssignment.status.in_(TAKEN),
        )
        .limit(1)
    )
    return ViewerRole.REVIEWER if found.first() else None


async def _own_round_copy(db: AsyncSession, f: File, m: Manuscript, user: User) -> bool:
    if not is_releasable(f):
        return False
    found = await db.execute(
        select(ReviewAssignment.id)
        .join(ReviewRound, ReviewRound.id == ReviewAssignment.round_id)
        .where(
            ReviewRound.review_copy_file_id == f.id,
            ReviewAssignment.user_id == user.id,
            ReviewAssignment.status.in_(TAKEN),
        )
        .limit(1)
    )
    return found.first() is not None


async def _own_upload(db: AsyncSession, f: File, m: Manuscript, user: User) -> bool:
    return f.uploaded_by == user.id and f.derived_from_id is None


def _round_blind_mode(
    db: Session, manuscript_id: uuid.UUID, requester_id: uuid.UUID | None
) -> BlindMode:
    """For the ai-gateway's rule 7: the blind mode of the requester's latest
    round on the manuscript. No such round counts as double-blind (fail closed)."""
    mode = db.scalar(
        select(ReviewRound.blind_mode)
        .join(ReviewAssignment, ReviewAssignment.round_id == ReviewRound.id)
        .where(
            ReviewRound.manuscript_id == manuscript_id,
            ReviewAssignment.user_id == requester_id,
            ReviewAssignment.status.in_(TAKEN),
        )
        .order_by(ReviewRound.number.desc())
        .limit(1)
    )
    return BlindMode(mode) if mode else BlindMode.DOUBLE_BLIND


register_viewer_role(_reviewer)
register_round_blind_mode(_round_blind_mode)
ACCESS[FileStage.REVIEW_COPY][ViewerRole.REVIEWER] = _own_round_copy
ACCESS[FileStage.REVIEW_ATTACHMENT][ViewerRole.REVIEWER] = _own_upload
