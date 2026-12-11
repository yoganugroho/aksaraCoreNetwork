"""
The author's view of decisions (SPEC-decisions R6; task D5): the sent
letters, oldest first, each with its included reviews' comments to the
author under their alias and the files it released. Nothing else of a
review: no ids, names or confidential comments. No drafts or
recommendations.

Only someone whose viewer role on the manuscript is AUTHOR gets it, so a
staff member who is an author gets it too (path 9) and everyone else 404.
The attachments are filtered by the same rule as downloads (`files.access`),
so the view never lists a file the author can't fetch.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.decisions import service
from app.files.access import ViewerRole, allowed_role, viewer_role
from app.files.review_copy import author_copy_of
from app.models.decision import Decision
from app.models.file import File, FileStage
from app.models.manuscript import Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.review import Review
from app.models.review_assignment import ReviewAssignment
from app.models.review_round import ReviewerAlias, ReviewRound
from app.models.user import User
from app.submissions.service import problem


@dataclass
class AuthorDecision:
    decision: Decision
    version_number: int
    reviews: list[tuple[int, str | None]]  # (alias number, comments to the author)
    attachments: list[File]


async def _included(
    db: AsyncSession, d: Decision
) -> list[tuple[Review, int, uuid.UUID, uuid.UUID]]:
    """(review, alias number, reviewer id, round's version id), alias order."""
    if not d.included_review_ids:
        return []
    rows = await db.execute(
        select(
            Review,
            ReviewerAlias.number,
            ReviewAssignment.user_id,
            ReviewRound.version_id,
        )
        .join(ReviewAssignment, ReviewAssignment.id == Review.assignment_id)
        .join(ReviewRound, ReviewRound.id == ReviewAssignment.round_id)
        .join(
            ReviewerAlias,
            (ReviewerAlias.manuscript_id == ReviewRound.manuscript_id)
            & (ReviewerAlias.user_id == ReviewAssignment.user_id),
        )
        .where(Review.id.in_([uuid.UUID(i) for i in d.included_review_ids]))
        .order_by(ReviewerAlias.number)
    )
    return [tuple(r) for r in rows.all()]


async def _review_copies(
    db: AsyncSession, m: Manuscript, user_id: uuid.UUID, version_id: uuid.UUID
) -> list[File]:
    uploads = await db.execute(
        select(File)
        .where(
            File.manuscript_id == m.id,
            File.version_id == version_id,
            File.stage == FileStage.REVIEW_ATTACHMENT,
            File.uploaded_by == user_id,
            File.derived_from_id.is_(None),
        )
        .order_by(File.created_at)
    )
    copies = [await author_copy_of(db, u) for u in uploads.scalars()]
    return [c for c in copies if c is not None]


async def author_decisions(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> list[AuthorDecision]:
    m = await db.get(Manuscript, manuscript_id)
    if m is None or await viewer_role(db, user, m) != ViewerRole.AUTHOR:
        raise problem(404, "not-found", "Not Found", "No such manuscript")
    sent = await db.execute(
        select(Decision, ManuscriptVersion.number)
        .join(ManuscriptVersion, ManuscriptVersion.id == Decision.version_id)
        .where(
            Decision.manuscript_id == m.id,
            Decision.kind == "DECISION",
            Decision.status == "SENT",
        )
        .order_by(Decision.sent_at, Decision.id)
    )
    out = []
    for d, number in sent.all():
        included = await _included(db, d)
        files = []
        for _, _, reviewer_id, version_id in included:
            files += await _review_copies(db, m, reviewer_id, version_id)
        files += await service.attachments(db, d)
        released = [
            f for f in files if await allowed_role(db, user, f, m, ViewerRole.AUTHOR)
        ]
        out.append(
            AuthorDecision(
                decision=d,
                version_number=number,
                reviews=[(alias, r.comments_to_author) for r, alias, _, _ in included],
                attachments=released,
            )
        )
    return out
