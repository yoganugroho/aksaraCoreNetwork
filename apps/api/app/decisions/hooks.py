"""
The files release predicate (SPEC-decisions R3, R4; files R5): what a sent
decision gives the author.

- A DECISION_ATTACHMENT once the decision that lists it is sent.
- A reviewer's REVIEW_ATTACHMENT upload once a sent decision includes that
  reviewer's review of the upload's version. `files` asks about the upload
  and hands the author only its stripped copy.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.files.access import register_decision_sent
from app.models.decision import Decision
from app.models.file import File, FileStage
from app.models.review import Review
from app.models.review_assignment import ReviewAssignment
from app.models.review_round import ReviewRound


async def _sent(db: AsyncSession, f: File) -> list[Decision]:
    rows = await db.execute(
        select(Decision).where(
            Decision.manuscript_id == f.manuscript_id,
            Decision.kind == "DECISION",
            Decision.status == "SENT",
        )
    )
    return list(rows.scalars())


@register_decision_sent
async def decision_sent(db: AsyncSession, f: File) -> bool:
    if f.stage == FileStage.DECISION_ATTACHMENT:
        return any(str(f.id) in d.attachment_ids for d in await _sent(db, f))
    if f.stage != FileStage.REVIEW_ATTACHMENT or f.uploaded_by is None:
        return False
    reviews = await db.execute(
        select(Review.id)
        .join(ReviewAssignment, ReviewAssignment.id == Review.assignment_id)
        .join(ReviewRound, ReviewRound.id == ReviewAssignment.round_id)
        .where(
            ReviewRound.manuscript_id == f.manuscript_id,
            ReviewRound.version_id == f.version_id,
            ReviewAssignment.user_id == f.uploaded_by,
            Review.submitted_at.is_not(None),
        )
    )
    ids = {str(i) for i in reviews.scalars()}
    return bool(ids) and any(
        ids & set(d.included_review_ids) for d in await _sent(db, f)
    )
