"""
The decision page (SPEC-decisions R2; task D2): every round's submitted
reviews with names, the recommendation counts per round, earlier decisions,
recommendations, and the versions with the author's response to reviewers.
Staff only: `reviews_for_editor` gives 404 to authors (path 9) and 403 to
staff who aren't the handling editor or the editor-in-chief.
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.decision import Decision
from app.models.file import File, FileComponent, FileStage
from app.models.manuscript_version import ManuscriptVersion
from app.models.review import Review
from app.models.review_assignment import ReviewAssignment
from app.models.user import User
from app.peer_review.reviews import reviews_for_editor


@dataclass
class ContextReview:
    round_number: int
    version_number: int
    assignment: ReviewAssignment
    reviewer: User
    alias: int | None
    review: Review
    attachments: list[File]


@dataclass
class ContextVersion:
    version: ManuscriptVersion
    response_to_reviewers: str | None
    response_files: list[File]


@dataclass
class Context:
    reviews: list[ContextReview]
    # [(round number, {type: count})], over submitted reviews
    recommendation_counts: list[tuple[int, dict[str, int]]]
    decisions: list[tuple[Decision, User | None]]  # sent, oldest first, with sender
    recommendations: list[tuple[Decision, User | None]]
    versions: list[ContextVersion]


async def decision_context(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> Context:
    reviews = [
        ContextReview(*row)
        for row in await reviews_for_editor(db, manuscript_id, user)
        # A replaced review isn't one the decision can use (pool-connector R5)
        if row[5].submitted_at is not None and row[5].replaced_by_id is None
    ]

    counts: dict[int, Counter] = {}
    for r in reviews:
        counts.setdefault(r.round_number, Counter())[r.review.recommendation] += 1

    rows = (
        await db.execute(
            select(Decision, User)
            .outerjoin(User, User.id == Decision.sent_by)
            .where(Decision.manuscript_id == manuscript_id, Decision.status == "SENT")
            .order_by(Decision.sent_at)
        )
    ).all()

    versions = (
        await db.execute(
            select(ManuscriptVersion)
            .where(
                ManuscriptVersion.manuscript_id == manuscript_id,
                ManuscriptVersion.submitted_at.is_not(None),
            )
            .order_by(ManuscriptVersion.number)
        )
    ).scalars()
    files = (
        await db.execute(
            select(File)
            .where(
                File.manuscript_id == manuscript_id,
                File.stage == FileStage.SUBMISSION,
                File.component == FileComponent.RESPONSE_TO_REVIEWERS,
                File.derived_from_id.is_(None),
            )
            .order_by(File.created_at)
        )
    ).scalars()
    by_version: dict[uuid.UUID, list[File]] = {}
    for f in files:
        by_version.setdefault(f.version_id, []).append(f)

    return Context(
        reviews=reviews,
        recommendation_counts=[(n, dict(c)) for n, c in sorted(counts.items())],
        decisions=[(d, u) for d, u in rows if d.kind == "DECISION"],
        recommendations=[(d, u) for d, u in rows if d.kind == "RECOMMENDATION"],
        versions=[
            ContextVersion(
                v,
                (v.snapshot or {}).get("response_to_reviewers"),
                by_version.get(v.id, []),
            )
            for v in versions
        ],
    )
