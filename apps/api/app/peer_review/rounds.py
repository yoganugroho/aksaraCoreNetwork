"""
Review rounds (SPEC-peer-review R1, task P2).

Starting a round freezes the journal's blind mode on it, asks `files` for the
review copy of the current submitted version and moves the manuscript to
UNDER_REVIEW. The editor closes the round (decision 1): the system only tells
them when enough reviews are in. Reopening lets them invite more reviewers.
State changes go through `editorial-workflow`, which checks the roles.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.editorial_workflow.assignments import visible
from app.editorial_workflow.state import transition
from app.events import Actor, emit
from app.files.review_copy import create_review_copy
from app.files.types import PDF
from app.journal_setup.service import get_journal_settings
from app.models.editor_assignment import EditorAssignment
from app.models.file import File, FileComponent, FileStage
from app.models.journal import BlindMode
from app.models.manuscript import EditorialState, Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.review_assignment import AssignmentStatus, ReviewAssignment
from app.models.review_round import ReviewRound
from app.models.user import User
from app.notifications.types import NotificationType
from app.peer_review.events import ROUND_CLOSED, ROUND_REOPENED, ROUND_STARTED
from app.services.notification_service import notify
from app.submissions.service import problem
from app.submissions.views import identity_strings

# The component whose PDF reviewers get (files R4)
_SOURCE = {
    BlindMode.SINGLE_BLIND: FileComponent.MANUSCRIPT,
    BlindMode.DOUBLE_BLIND: FileComponent.BLINDED_MANUSCRIPT,
}


async def _submitted_version(db: AsyncSession, m: Manuscript) -> ManuscriptVersion:
    version = (
        await db.execute(
            select(ManuscriptVersion)
            .where(
                ManuscriptVersion.manuscript_id == m.id,
                ManuscriptVersion.submitted_at.is_not(None),
            )
            .order_by(ManuscriptVersion.number.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if version is None:
        raise problem(
            409,
            "not-submitted",
            "Not Submitted",
            "This manuscript has no submitted version",
        )
    return version


async def _source_file(
    db: AsyncSession, version: ManuscriptVersion, blind: BlindMode
) -> File:
    component = _SOURCE[blind]
    file = (
        await db.execute(
            select(File)
            .where(
                File.version_id == version.id,
                File.stage == FileStage.SUBMISSION,
                File.component == component,
                File.media_type == PDF,
            )
            .order_by(File.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if file is None:
        raise problem(
            422,
            "no-review-source",
            "No File for Reviewers",
            f"This version has no {component.value.lower().replace('_', ' ')} PDF to make the review copy from",
        )
    return file


async def rounds_of(db: AsyncSession, manuscript_id: uuid.UUID) -> list[ReviewRound]:
    rows = await db.execute(
        select(ReviewRound)
        .where(ReviewRound.manuscript_id == manuscript_id)
        .order_by(ReviewRound.number)
        .execution_options(populate_existing=True)
    )
    return list(rows.scalars())


async def _round(
    db: AsyncSession, manuscript_id: uuid.UUID, number: int
) -> ReviewRound:
    found = (
        await db.execute(
            select(ReviewRound)
            .where(
                ReviewRound.manuscript_id == manuscript_id, ReviewRound.number == number
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if found is None:
        raise problem(404, "not-found", "Not Found", "No such review round")
    return found


async def _submitted_count(db: AsyncSession, round_id: uuid.UUID) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(ReviewAssignment)
        .where(
            ReviewAssignment.round_id == round_id,
            ReviewAssignment.status == AssignmentStatus.SUBMITTED.value,
        )
    )


# ── Start, close, reopen ────────────────────────────────────────────────────


async def start_round(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> ReviewRound:
    m, _ = await visible(db, manuscript_id, user, lock=True)
    version = await _submitted_version(db, m)
    settings = await get_journal_settings(db, m.journal_id)
    blind = settings.blind_mode  # frozen on the round from here on
    source = await _source_file(db, version, blind)
    number = (
        await db.scalar(
            select(func.coalesce(func.max(ReviewRound.number), 0)).where(
                ReviewRound.manuscript_id == m.id
            )
        )
    ) + 1

    await transition(db, m, EditorialState.UNDER_REVIEW, Actor.user(user.id), {})
    copy = await create_review_copy(db, source, blind, await identity_strings(db, m))
    rnd = ReviewRound(
        id=uuid.uuid4(),
        manuscript_id=m.id,
        version_id=version.id,
        number=number,
        blind_mode=blind.value,
        review_copy_file_id=copy.id,
        started_by=user.id,
        started_at=datetime.now(UTC),
    )
    db.add(rnd)
    emit(
        db,
        ROUND_STARTED,
        actor=Actor.user(user.id),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"round_id": rnd.id, "number": number, "blind_mode": blind.value},
    )
    await db.commit()
    await db.refresh(rnd)
    return rnd


async def close_round(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    number: int,
    user: User,
    reason: str | None,
) -> ReviewRound:
    m, _ = await visible(db, manuscript_id, user, lock=True)
    rnd = await _round(db, m.id, number)
    if rnd.closed_at is not None:
        raise problem(
            409, "round-closed", "Round Closed", "This round is already closed"
        )
    submitted = await _submitted_count(db, rnd.id)
    reason = (reason or "").strip() or None
    if submitted == 0 and reason is None:
        raise problem(
            422,
            "reason-required",
            "Reason Required",
            "No review has been submitted in this round: say why you are closing it",
        )
    await transition(db, m, EditorialState.AWAITING_DECISION, Actor.user(user.id), {})

    # Invitations not answered yet lapse; accepted reviewers still writing are told.
    await db.execute(
        update(ReviewAssignment)
        .where(
            ReviewAssignment.round_id == rnd.id,
            ReviewAssignment.status == AssignmentStatus.INVITED.value,
        )
        .values(status=AssignmentStatus.CANCELLED.value, responded_at=datetime.now(UTC))
    )
    writing = (
        await db.execute(
            select(User)
            .join(ReviewAssignment, ReviewAssignment.user_id == User.id)
            .where(
                ReviewAssignment.round_id == rnd.id,
                ReviewAssignment.status == AssignmentStatus.ACCEPTED.value,
            )
        )
    ).scalars()
    settings = await get_journal_settings(db, m.journal_id)
    for reviewer in writing:
        # Reviewer-facing: the journal and the round only, never the authors.
        await notify(
            db,
            type=NotificationType.PEER_REVIEW_ROUND_CLOSED,
            recipient=reviewer,
            context={"name": reviewer.full_name, "journal_name": settings.name},
            journal_id=m.journal_id,
            link_path="/dashboard/reviews",
        )

    rnd.closed_at, rnd.closed_by, rnd.close_reason = datetime.now(UTC), user.id, reason
    emit(
        db,
        ROUND_CLOSED,
        actor=Actor.user(user.id),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"round_id": rnd.id, "number": rnd.number, "reviews": submitted},
    )
    await db.commit()
    await db.refresh(rnd)
    return rnd


async def reopen_round(
    db: AsyncSession, manuscript_id: uuid.UUID, number: int, user: User
) -> ReviewRound:
    m, _ = await visible(db, manuscript_id, user, lock=True)
    rnd = await _round(db, m.id, number)
    latest = max(r.number for r in await rounds_of(db, m.id))
    if rnd.closed_at is None or rnd.number != latest:
        raise problem(
            409,
            "not-reopenable",
            "Can't Reopen",
            "Only the latest round, once closed, can be reopened",
        )
    await transition(db, m, EditorialState.UNDER_REVIEW, Actor.user(user.id), {})
    rnd.closed_at, rnd.closed_by, rnd.reopened_at = None, None, datetime.now(UTC)
    emit(
        db,
        ROUND_REOPENED,
        actor=Actor.user(user.id),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"round_id": rnd.id, "number": rnd.number},
    )
    await db.commit()
    await db.refresh(rnd)
    return rnd


# ── "Enough reviews are in" (called when a review is submitted, P4) ─────────


async def review_submitted(db: AsyncSession, rnd: ReviewRound) -> bool:
    """Tell the manuscript's editors when the round reaches the journal's
    number of reviewers per paper. Never closes the round (decision 1).
    Returns whether it told them. In the caller's transaction."""
    m = await db.get(Manuscript, rnd.manuscript_id)
    settings = await get_journal_settings(db, m.journal_id)
    if await _submitted_count(db, rnd.id) != settings.reviewers_per_paper:
        return False
    editors = (
        await db.execute(
            select(User)
            .join(EditorAssignment, EditorAssignment.user_id == User.id)
            .where(
                EditorAssignment.manuscript_id == m.id,
                EditorAssignment.removed_at.is_(None),
            )
        )
    ).scalars()
    for editor in editors:
        await notify(
            db,
            type=NotificationType.PEER_REVIEW_ENOUGH_REVIEWS,
            recipient=editor,
            context={
                "name": editor.full_name,
                "journal_name": settings.name,
                "number": f"{settings.short_name.upper()}-{m.number:04d}"
                if m.number
                else "",
                "reviews": settings.reviewers_per_paper,
            },
            journal_id=m.journal_id,
            link_path=f"/dashboard/journals/{m.journal_id}/submissions/{m.id}",
        )
    return True
