"""
The reviewer portal and the review (SPEC-peer-review R4, R5; task P4).

A reviewer reaches only their own accepted assignments, through the reviewer
schema (leak path 1): the reviewed version's title, abstract and keywords as
submitted, the journal's review guidelines, their due date and alias, the
round's review copy once releasable, and their review. The review is a draft
saved as they type; submitting freezes it, tells the handling editors and
may send the "enough reviews" notice (rounds.review_submitted).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.editorial_workflow.state import is_handling_editor
from app.events import Actor, emit
from app.files.review_copy import is_releasable
from app.files.service import FileService
from app.journal_setup.service import JournalSettings, get_journal_settings
from app.models.editor_assignment import EditorAssignment
from app.models.file import File, FileStage
from app.models.journal_membership import RoleEnum
from app.models.manuscript import Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.review import Review
from app.models.review_assignment import AssignmentStatus, ReviewAssignment
from app.models.review_round import ReviewerAlias, ReviewRound
from app.models.user import User
from app.notifications.types import NotificationType
from app.peer_review.catalog import QUESTIONS, RECOMMENDATIONS
from app.peer_review.events import REVIEW_REOPENED, REVIEW_SUBMITTED
from app.peer_review.rounds import review_submitted
from app.services.notification_service import notify
from app.submissions.service import problem

S = AssignmentStatus
_RECOMMENDATIONS = frozenset(r.id for r in RECOMMENDATIONS)
_QUESTIONS = {q.id: q for q in QUESTIONS}
TEXT_MAX = 50000


@dataclass
class Portal:
    """One assignment as its reviewer may see it."""

    assignment: ReviewAssignment
    round: ReviewRound
    manuscript: Manuscript
    settings: JournalSettings
    alias: int
    texts: dict[str, Any]  # title, abstract, keywords as submitted
    review: Review | None
    copy: File | None  # the round's review copy, releasable
    attachments: list[File]


def _not_found() -> Exception:
    return problem(404, "not-found", "Not Found", "No such review")


async def _own(
    db: AsyncSession, assignment_id: uuid.UUID, user: User
) -> tuple[ReviewAssignment, ReviewRound, Manuscript]:
    a = await db.get(ReviewAssignment, assignment_id, populate_existing=True)
    if (
        a is None
        or a.user_id != user.id
        or a.status not in (S.ACCEPTED.value, S.SUBMITTED.value)
    ):
        raise _not_found()
    rnd = await db.get(ReviewRound, a.round_id)
    return a, rnd, await db.get(Manuscript, rnd.manuscript_id)


async def _texts(
    db: AsyncSession, rnd: ReviewRound, settings: JournalSettings
) -> dict[str, Any]:
    """From the reviewed version's snapshot: never contributors or declarations."""
    version = await db.get(ManuscriptVersion, rnd.version_id)
    texts = (version.snapshot or {}).get("texts") or []
    t = next(
        (x for x in texts if x["language"] == settings.primary_language),
        texts[0] if texts else {},
    )
    return {
        "title": t.get("title") or "",
        "abstract": t.get("abstract") or "",
        "keywords": t.get("keywords") or [],
    }


async def _review(db: AsyncSession, a: ReviewAssignment) -> Review | None:
    """The assignment's current review: not one replaced after a revision
    request."""
    return (
        await db.execute(
            select(Review)
            .where(Review.assignment_id == a.id, Review.replaced_by_id.is_(None))
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def _attachments(db: AsyncSession, rnd: ReviewRound, user: User) -> list[File]:
    rows = await db.execute(
        select(File)
        .where(
            File.version_id == rnd.version_id,
            File.stage == FileStage.REVIEW_ATTACHMENT,
            File.uploaded_by == user.id,
            File.derived_from_id.is_(None),
        )
        .order_by(File.created_at)
    )
    return list(rows.scalars())


async def portal(db: AsyncSession, assignment_id: uuid.UUID, user: User) -> Portal:
    a, rnd, m = await _own(db, assignment_id, user)
    settings = await get_journal_settings(db, m.journal_id)
    alias = await db.scalar(
        select(ReviewerAlias.number).where(
            ReviewerAlias.manuscript_id == m.id, ReviewerAlias.user_id == user.id
        )
    )
    copy = (
        await db.get(File, rnd.review_copy_file_id) if rnd.review_copy_file_id else None
    )
    return Portal(
        assignment=a,
        round=rnd,
        manuscript=m,
        settings=settings,
        alias=alias,
        texts=await _texts(db, rnd, settings),
        review=await _review(db, a),
        copy=copy if copy and is_releasable(copy) else None,
        attachments=await _attachments(db, rnd, user),
    )


async def my_assignments(db: AsyncSession, user: User) -> list[Portal]:
    ids = (
        await db.execute(
            select(ReviewAssignment.id)
            .where(
                ReviewAssignment.user_id == user.id,
                ReviewAssignment.status.in_([S.ACCEPTED.value, S.SUBMITTED.value]),
            )
            .order_by(ReviewAssignment.due_at)
        )
    ).scalars()
    return [await portal(db, i, user) for i in list(ids)]


# ── Writing the review ──────────────────────────────────────────────────────


async def _writable(
    db: AsyncSession, assignment_id: uuid.UUID, user: User
) -> tuple[ReviewAssignment, ReviewRound, Manuscript]:
    a, rnd, m = await _own(db, assignment_id, user)
    if a.status == S.SUBMITTED.value:
        raise problem(
            409,
            "review-submitted",
            "Review Submitted",
            "A submitted review can't be changed",
        )
    if rnd.closed_at is not None:
        raise problem(
            409,
            "round-closed",
            "Round Closed",
            "The editor has closed this review round",
        )
    return a, rnd, m


def _check(values: dict[str, Any]) -> dict[str, Any]:
    errors: dict[str, str] = {}
    rec = values.get("recommendation")
    if rec is not None and rec not in _RECOMMENDATIONS:
        errors["recommendation"] = "Choose one of the recommendations"
    for field in ("comments_to_author", "confidential_comments"):
        if values.get(field) and len(values[field]) > TEXT_MAX:
            errors[field] = f"Keep it to {TEXT_MAX} characters"
    answers = values.get("answers") or {}
    for key, value in answers.items():
        q = _QUESTIONS.get(key)
        if q is None:
            errors[f"answers.{key}"] = "Unknown question"
        elif (
            not isinstance(value, int)
            or isinstance(value, bool)
            or not 1 <= value <= q.scale
        ):
            errors[f"answers.{key}"] = f"Rate it from 1 to {q.scale}"
    if errors:
        exc = problem(422, "validation", "Invalid Review", "Some fields are not valid")
        exc.detail["errors"] = [{"field": f, "message": m} for f, m in errors.items()]
        raise exc
    return values


async def save_draft(
    db: AsyncSession, assignment_id: uuid.UUID, user: User, values: dict[str, Any]
) -> Review:
    """Autosave: only the fields sent change."""
    a, _, _ = await _writable(db, assignment_id, user)
    _check(values)
    review = await _review(db, a) or Review(
        id=uuid.uuid4(), assignment_id=a.id, answers={}
    )
    db.add(review)
    for field in ("recommendation", "comments_to_author", "confidential_comments"):
        if field in values:
            setattr(review, field, values[field] or None)
    if "answers" in values:
        review.answers = values["answers"] or {}
    await db.commit()
    await db.refresh(review)
    return review


async def add_attachment(
    db: AsyncSession,
    assignment_id: uuid.UUID,
    user: User,
    *,
    data: bytes,
    filename: str,
) -> File:
    a, rnd, m = await _writable(db, assignment_id, user)
    version = await db.get(ManuscriptVersion, rnd.version_id)
    # Stripped into a derived copy for authors by `files` (R4, decision 4)
    f = await FileService(db).add_file(
        manuscript=m,
        version=version,
        stage=FileStage.REVIEW_ATTACHMENT,
        data=data,
        original_filename=filename,
        uploaded_by=user.id,
    )
    await db.commit()
    await db.refresh(f)
    return f


async def submit(db: AsyncSession, assignment_id: uuid.UUID, user: User) -> Review:
    a, rnd, m = await _writable(db, assignment_id, user)
    review = await _review(db, a)
    if review is None or review.recommendation is None:
        raise problem(
            422,
            "recommendation-required",
            "Recommendation Required",
            "Choose a recommendation before submitting",
        )
    now = datetime.now(UTC)
    review.submitted_at = now
    a.status = S.SUBMITTED.value
    emit(
        db,
        REVIEW_SUBMITTED,
        actor=Actor.user(user.id),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"assignment_id": a.id},
    )
    await db.flush()
    settings = await get_journal_settings(db, m.journal_id)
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
    number = f"{settings.short_name.upper()}-{m.number:04d}" if m.number else ""
    for editor in list(editors):
        await notify(
            db,
            type=NotificationType.PEER_REVIEW_REVIEW_SUBMITTED,
            recipient=editor,
            context={
                "name": editor.full_name,
                "journal_name": settings.name,
                "number": number,
            },
            journal_id=m.journal_id,
            link_path=f"/dashboard/journals/{m.journal_id}/submissions/{m.id}",
        )
    await review_submitted(db, rnd)
    await db.commit()
    await db.refresh(review)
    return review


# ── The one replacement review (SPEC-pool-connector R5) ─────────────────────


async def reopen_for_replacement(
    db: AsyncSession, a: ReviewAssignment, *, reason: str, actor: Actor
) -> Review:
    """A pool reviewer's submitted review, reopened once: it stays frozen and
    visible to staff, pointing at a new draft the reviewer now writes; only
    that one counts for the decision. The caller checks who may ask (the
    pool connector's "Ask for one revision"), in its transaction."""
    rnd = await db.get(ReviewRound, a.round_id)
    if a.pool_job_id is None:
        raise problem(
            409,
            "not-a-pool-review",
            "Not a Pool Review",
            "Only a review from the reviewer pool can be replaced",
        )
    current = await _review(db, a)
    if a.status != S.SUBMITTED.value or current is None or current.submitted_at is None:
        raise problem(
            409, "review-not-submitted", "Not Submitted", "The review isn't submitted"
        )
    reviews_so_far = await db.scalar(
        select(func.count(Review.id)).where(Review.assignment_id == a.id)
    )
    if reviews_so_far > 1:
        raise problem(
            409,
            "revision-already-used",
            "Revision Already Used",
            "This review was already replaced once",
        )
    if rnd.closed_at is not None:
        raise problem(
            409,
            "round-closed",
            "Round Closed",
            "Reopen the round to ask for a revision",
        )
    replacement = uuid.uuid4()
    # The first points at the replacement before it's written: the foreign
    # key is deferred, and the one-current-review index then holds
    await db.execute(
        update(Review).where(Review.id == current.id).values(replaced_by_id=replacement)
    )
    review = Review(id=replacement, assignment_id=a.id, answers={})
    db.add(review)
    a.status = S.ACCEPTED.value
    a.revision_reason = reason.strip()
    rnd_manuscript = await db.get(Manuscript, rnd.manuscript_id)
    emit(
        db,
        REVIEW_REOPENED,
        actor=actor,
        journal_id=rnd_manuscript.journal_id,
        manuscript_id=rnd_manuscript.id,
        payload={"assignment_id": a.id},
    )
    await db.flush()
    return review


# ── The editor's view of the reviews ────────────────────────────────────────


async def reviews_for_editor(db: AsyncSession, manuscript_id: uuid.UUID, user: User):
    """Every assignment that has a review, with names (staff only, R5)."""
    from app.editorial_workflow.assignments import visible

    m, roles = await visible(db, manuscript_id, user)
    if RoleEnum.EDITOR_IN_CHIEF not in roles and not await is_handling_editor(
        db, m, user.id
    ):
        raise problem(
            403,
            "forbidden",
            "Forbidden",
            "Only the handling editor or editor-in-chief can read the reviews",
        )
    rows = await db.execute(
        select(ReviewRound.number, ReviewAssignment, User, ReviewerAlias.number, Review)
        .join(ReviewAssignment, ReviewAssignment.round_id == ReviewRound.id)
        .join(User, User.id == ReviewAssignment.user_id)
        .join(Review, Review.assignment_id == ReviewAssignment.id)
        .outerjoin(
            ReviewerAlias,
            (ReviewerAlias.manuscript_id == ReviewRound.manuscript_id)
            & (ReviewerAlias.user_id == User.id),
        )
        .where(ReviewRound.manuscript_id == m.id)
        .order_by(ReviewRound.number, ReviewerAlias.number)
        .execution_options(populate_existing=True)
    )
    out = []
    for round_number, a, reviewer, alias, review in rows.all():
        rnd = await db.get(ReviewRound, a.round_id)
        files = await _attachments(db, rnd, reviewer)
        version_number = (await db.get(ManuscriptVersion, rnd.version_id)).number
        out.append((round_number, version_number, a, reviewer, alias, review, files))
    return out
