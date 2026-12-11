"""
Recording decisions and recommendations (SPEC-decisions R1, R3; tasks D2, D3).

A handling editor recommends a type with a note; the editor-in-chief is
told. A recommendation is recorded as sent and never changes. Staff who are
authors of the manuscript can't see it as staff (`visible` gives 404).

A decision starts as the manuscript's one draft. Only someone who may send
its type (decision 1) creates or edits it, and only while the manuscript
awaits a decision. Sending (task D4) refuses a letter that names any
reviewer of the manuscript, then freezes the row, moves the state through
the workflow, opens the revision and emits `decisions.decision.sent`.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.decisions import letters
from app.decisions.catalog import TYPES
from app.decisions.events import DECISION_SENT
from app.editorial_workflow import desk
from app.editorial_workflow.assignments import visible
from app.editorial_workflow.state import is_author, is_handling_editor, transition
from app.editorial_workflow.transitions import Role
from app.events import Actor, emit
from app.files.service import FileService
from app.journal_setup.service import get_journal_settings
from app.models.decision import Decision
from app.models.file import File, FileStage
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import EditorialState, Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.review import Review
from app.models.review_assignment import ReviewAssignment
from app.models.review_round import ReviewerAlias, ReviewRound
from app.models.user import User
from app.notifications.types import NotificationType
from app.peer_review import invitations
from app.services.notification_service import notify
from app.submissions import revision
from app.submissions.service import problem
from app.submissions.submit import display_number


def _awaiting_decision(m: Manuscript) -> None:
    if m.editorial_state != EditorialState.AWAITING_DECISION.value:
        raise problem(
            409,
            "invalid-state",
            "Invalid State",
            "A decision can only be made while the manuscript awaits one",
        )


async def _latest(db: AsyncSession, m: Manuscript):
    version = await db.scalar(
        select(ManuscriptVersion)
        .where(ManuscriptVersion.manuscript_id == m.id)
        .order_by(ManuscriptVersion.number.desc())
        .limit(1)
    )
    round_id = await db.scalar(
        select(ReviewRound.id).where(
            ReviewRound.manuscript_id == m.id,
            ReviewRound.number
            == select(func.max(ReviewRound.number))
            .where(ReviewRound.manuscript_id == m.id)
            .scalar_subquery(),
        )
    )
    return version, round_id


async def recommend(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, type_id: str, note: str
) -> Decision:
    m, _ = await visible(db, manuscript_id, user, lock=True)
    if not await is_handling_editor(db, m, user.id):
        raise problem(
            403,
            "forbidden",
            "Forbidden",
            "Only the handling editor can recommend a decision",
        )
    _awaiting_decision(m)
    version, round_id = await _latest(db, m)
    now = datetime.now(UTC)
    rec = Decision(
        manuscript_id=m.id,
        version_id=version.id,
        round_id=round_id,
        kind="RECOMMENDATION",
        type=type_id,
        status="SENT",
        letter_text=note,
        created_by=user.id,
        sent_by=user.id,
        sent_at=now,
    )
    db.add(rec)
    await db.flush()

    settings = await get_journal_settings(db, m.journal_id)
    chiefs = (
        await db.execute(
            select(User)
            .join(JournalMembership, JournalMembership.user_id == User.id)
            .where(
                JournalMembership.journal_id == m.journal_id,
                JournalMembership.role == RoleEnum.EDITOR_IN_CHIEF,
            )
            .distinct()
        )
    ).scalars()
    for chief in list(chiefs):
        if await is_author(db, m, chief.id):
            continue  # an author never gets the editors' notice (path 9)
        await notify(
            db,
            type=NotificationType.DECISIONS_RECOMMENDATION,
            recipient=chief,
            context={
                "name": chief.full_name,
                "journal_name": settings.name,
                "number": display_number(settings.short_name, m.number) or "",
                "editor_name": user.full_name,
                "recommendation": TYPES[type_id].name,
            },
            journal_id=m.journal_id,
            link_path=f"/dashboard/journals/{m.journal_id}/submissions/{m.id}",
        )
    await db.commit()
    await db.refresh(rec)
    return rec


# ── Drafts (R3, task D3) ────────────────────────────────────────────────────


def _invalid(field: str, message: str):
    return problem(422, "validation", "Invalid Decision", message, {field: message})


async def _deciders(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, *, lock: bool = True
) -> tuple[Manuscript, frozenset[Role]]:
    """The manuscript and the user's deciding roles on it, or 403."""
    m, roles = await visible(db, manuscript_id, user, lock=lock)
    mine = set()
    if RoleEnum.EDITOR_IN_CHIEF in roles:
        mine.add(Role.EIC)
    if await is_handling_editor(db, m, user.id):
        mine.add(Role.HANDLING_EDITOR)
    if not mine:
        raise problem(
            403,
            "forbidden",
            "Forbidden",
            "Only the handling editor or editor-in-chief can make a decision",
        )
    return m, frozenset(mine)


def _may_send(type_id: str, mine: frozenset[Role]) -> None:
    if not TYPES[type_id].roles & mine:
        raise problem(
            403,
            "type-not-allowed",
            "Type Not Allowed",
            f"You can't send a {TYPES[type_id].name.lower()} decision; recommend it instead",
        )


async def _submitted_reviews(
    db: AsyncSession, m: Manuscript
) -> dict[str, tuple[Review, int, int]]:
    """review id -> (review, alias number, round number), submitted only."""
    rows = await db.execute(
        select(Review, ReviewerAlias.number, ReviewRound.number)
        .join(ReviewAssignment, ReviewAssignment.id == Review.assignment_id)
        .join(ReviewRound, ReviewRound.id == ReviewAssignment.round_id)
        .join(
            ReviewerAlias,
            (ReviewerAlias.manuscript_id == ReviewRound.manuscript_id)
            & (ReviewerAlias.user_id == ReviewAssignment.user_id),
        )
        .where(
            ReviewRound.manuscript_id == m.id,
            Review.submitted_at.is_not(None),
            # A replaced review stays in history but never reaches the author
            Review.replaced_by_id.is_(None),
        )
    )
    return {str(r.id): (r, a, n) for r, a, n in rows.all()}


def _included(
    given: list[str], reviews: dict[str, tuple[Review, int, int]]
) -> list[str]:
    unknown = [rid for rid in given if rid not in reviews]
    if unknown:
        raise _invalid(
            "included_review_ids",
            "Only submitted reviews of this manuscript can be included",
        )
    # Alias order, then round: the order of the reviews block
    return sorted(set(given), key=lambda rid: (reviews[rid][1], reviews[rid][2]))


def _due(type_id: str, given: dict[str, Any]) -> date | None:
    """The due date from the request, or the type's default (decision 6)."""
    t = TYPES[type_id]
    if t.revision_due is None:
        if given.get("revision_due_on") is not None:
            raise _invalid("revision_due_on", "Only a revision decision has a due date")
        return None
    if "revision_due_on" not in given:
        return datetime.now(UTC).date() + t.revision_due
    if given["revision_due_on"] is None:
        raise _invalid("revision_due_on", "A revision decision needs a due date")
    return given["revision_due_on"]


def included_comments(
    d: Decision, reviews: dict[str, tuple[Review, int, int]]
) -> list[tuple[int, str | None]]:
    """(alias number, comments to the author) of the included reviews: all a
    letter, or the AI drafting one, may read of a review."""
    return [
        (reviews[rid][1], reviews[rid][0].comments_to_author)
        for rid in d.included_review_ids
    ]


async def letter_fields(
    db: AsyncSession,
    m: Manuscript,
    d: Decision,
    user: User,
    reviews: dict[str, tuple[Review, int, int]],
) -> dict[str, str]:
    """The placeholders' values (catalog.PLACEHOLDERS)."""
    version = await db.get(ManuscriptVersion, d.version_id)
    fields = await desk._placeholders(db, m, version, user)
    return {
        **fields,
        "due_date": letters.due_date(d.revision_due_on),
        "reviews_block": letters.reviews_block(included_comments(d, reviews)),
    }


async def _letter(
    db: AsyncSession,
    m: Manuscript,
    d: Decision,
    user: User,
    reviews: dict[str, tuple[Review, int, int]],
) -> str:
    return letters.render(d.type, await letter_fields(db, m, d, user, reviews))


async def open_draft(db: AsyncSession, manuscript_id: uuid.UUID) -> Decision | None:
    return await db.scalar(
        select(Decision).where(
            Decision.manuscript_id == manuscript_id,
            Decision.kind == "DECISION",
            Decision.status == "DRAFT",
        )
    )


async def _draft(db: AsyncSession, m: Manuscript, decision_id: uuid.UUID) -> Decision:
    d = await db.get(Decision, decision_id, with_for_update=True)
    if d is None or d.manuscript_id != m.id or d.kind != "DECISION":
        raise problem(404, "not-found", "Not Found", "No such decision")
    if d.status != "DRAFT":
        raise problem(
            409, "decision-sent", "Decision Sent", "A sent decision can't be changed"
        )
    return d


async def create_draft(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, values: dict[str, Any]
) -> Decision:
    """`values` holds only the fields the request set."""
    m, mine = await _deciders(db, manuscript_id, user)
    _awaiting_decision(m)
    type_id = values["type"]
    _may_send(type_id, mine)
    if await open_draft(db, m.id) is not None:
        raise problem(
            409,
            "draft-exists",
            "Draft Exists",
            "This manuscript already has a draft decision",
        )
    reviews = await _submitted_reviews(db, m)
    version, round_id = await _latest(db, m)
    if "included_review_ids" in values:
        included = _included([str(i) for i in values["included_review_ids"]], reviews)
    else:
        latest = max((n for _, _, n in reviews.values()), default=None)
        included = _included(
            [rid for rid, (_, _, n) in reviews.items() if n == latest], reviews
        )
    d = Decision(
        manuscript_id=m.id,
        version_id=version.id,
        round_id=round_id,
        kind="DECISION",
        type=type_id,
        status="DRAFT",
        included_review_ids=included,
        revision_due_on=_due(type_id, values),
        created_by=user.id,
    )
    d.letter_text = values.get("letter_text") or await _letter(db, m, d, user, reviews)
    db.add(d)
    await db.commit()
    await db.refresh(d)
    return d


async def update_draft(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    decision_id: uuid.UUID,
    user: User,
    values: dict[str, Any],
) -> Decision:
    """`values` holds only the fields the request set; `letter_text: None`
    renders the template again."""
    m, mine = await _deciders(db, manuscript_id, user)
    _awaiting_decision(m)
    d = await _draft(db, m, decision_id)
    _may_send(d.type, mine)
    reviews = await _submitted_reviews(db, m)
    if values.get("type") not in (None, d.type):
        _may_send(values["type"], mine)
        d.type = values["type"]
        d.revision_due_on = _due(d.type, values)
    elif "revision_due_on" in values:
        d.revision_due_on = _due(d.type, values)
    if "included_review_ids" in values:
        d.included_review_ids = _included(
            [str(i) for i in values["included_review_ids"] or []], reviews
        )
    if "letter_text" in values:
        d.letter_text = values["letter_text"] or await _letter(db, m, d, user, reviews)
    await db.commit()
    await db.refresh(d)
    return d


async def add_attachment(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    decision_id: uuid.UUID,
    user: User,
    *,
    data: bytes,
    filename: str,
) -> File:
    """A DECISION_ATTACHMENT PDF, released to the author when the decision is sent."""
    m, mine = await _deciders(db, manuscript_id, user)
    _awaiting_decision(m)
    d = await _draft(db, m, decision_id)
    _may_send(d.type, mine)
    f = await FileService(db).add_file(
        manuscript=m,
        version=await db.get(ManuscriptVersion, d.version_id),
        stage=FileStage.DECISION_ATTACHMENT,
        data=data,
        original_filename=filename,
        uploaded_by=user.id,
    )
    d.attachment_ids = [*d.attachment_ids, str(f.id)]
    await db.commit()
    await db.refresh(f)
    return f


async def attachments(db: AsyncSession, d: Decision) -> list[File]:
    if not d.attachment_ids:
        return []
    found = await db.execute(
        select(File)
        .where(File.id.in_([uuid.UUID(i) for i in d.attachment_ids]))
        .order_by(File.created_at)
    )
    return list(found.scalars())


async def preview(
    db: AsyncSession, manuscript_id: uuid.UUID, decision_id: uuid.UUID, user: User
) -> tuple[Decision, str, list[tuple[str, int]], list[File]]:
    """The draft as the author will get it: subject, letter, the included
    reviews by alias, attachments."""
    m, _ = await _deciders(db, manuscript_id, user, lock=False)
    d = await _draft(db, m, decision_id)
    settings = await get_journal_settings(db, m.journal_id)
    number = display_number(settings.short_name, m.number) or ""
    reviews = await _submitted_reviews(db, m)
    included = [
        (rid, reviews[rid][1]) for rid in d.included_review_ids if rid in reviews
    ]
    subject = f"{number}: {TYPES[d.type].name}"
    return d, subject, included, await attachments(db, d)


# ── Sending (R4, task D4) ───────────────────────────────────────────────────


async def _reviewer_identities(db: AsyncSession, m: Manuscript) -> set[str]:
    """The names and emails of everyone invited in any round of the manuscript."""
    rows = await db.execute(
        select(
            ReviewAssignment.invited_name,
            ReviewAssignment.invited_email,
            User.full_name,
            User.email,
        )
        .join(ReviewRound, ReviewRound.id == ReviewAssignment.round_id)
        .outerjoin(User, User.id == ReviewAssignment.user_id)
        .where(ReviewRound.manuscript_id == m.id)
    )
    return {s.strip().lower() for row in rows.all() for s in row if s and s.strip()}


def _names_one(letter: str, identities: set[str]) -> bool:
    low = letter.lower()
    return any(re.search(rf"(?<!\w){re.escape(s)}(?!\w)", low) for s in identities)


async def _review_uploads(db: AsyncSession, d: Decision) -> int:
    """How many reviewer attachments the included reviews have."""
    if not d.included_review_ids:
        return 0
    return await db.scalar(
        select(func.count(File.id))
        .join(ReviewAssignment, ReviewAssignment.user_id == File.uploaded_by)
        .join(
            ReviewRound,
            (ReviewRound.id == ReviewAssignment.round_id)
            & (ReviewRound.version_id == File.version_id),
        )
        .join(Review, Review.assignment_id == ReviewAssignment.id)
        .where(
            Review.id.in_([uuid.UUID(i) for i in d.included_review_ids]),
            File.manuscript_id == d.manuscript_id,
            File.stage == FileStage.REVIEW_ATTACHMENT,
            File.derived_from_id.is_(None),
        )
    )


async def _round_reviewers(db: AsyncSession, d: Decision) -> list[User]:
    """Who submitted a review in the deciding round."""
    if d.round_id is None:
        return []
    rows = await db.execute(
        select(User)
        .join(ReviewAssignment, ReviewAssignment.user_id == User.id)
        .join(Review, Review.assignment_id == ReviewAssignment.id)
        .where(
            ReviewAssignment.round_id == d.round_id,
            Review.submitted_at.is_not(None),
            Review.replaced_by_id.is_(None),
        )
        .order_by(User.email)
    )
    return list(rows.scalars())


async def send(
    db: AsyncSession, manuscript_id: uuid.UUID, decision_id: uuid.UUID, user: User
) -> Decision:
    """Freeze the draft, move the state, open the revision and emit the event,
    in one transaction; the notices go out when it commits."""
    m, mine = await _deciders(db, manuscript_id, user)
    d = await _draft(db, m, decision_id)  # FOR UPDATE: a second send gets 409
    _may_send(d.type, mine)
    if _names_one(d.letter_text or "", await _reviewer_identities(db, m)):
        raise problem(
            422,
            "letter-names-a-reviewer",
            "Letter Names a Reviewer",
            "The letter names a reviewer of this manuscript; refer to reviewers "
            "by their alias",
        )
    t = TYPES[d.type]
    version = await db.get(ManuscriptVersion, d.version_id)
    fields = await desk._placeholders(db, m, version, user)  # before the state moves
    actor = Actor.user(user.id)

    await transition(db, m, t.target, actor, {})  # 409 outside AWAITING_DECISION
    from app.decisions import letter_draft  # it imports this module

    await letter_draft.record_at_send(db, d, user)  # the AI draft's disposition
    now = datetime.now(UTC)
    d.status, d.sent_by, d.sent_at = "SENT", user.id, now
    emit(
        db,
        DECISION_SENT,
        actor=actor,
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"decision_id": d.id, "type": d.type},
    )
    if t.revision_due is not None:
        await revision.open_revision(db, m, actor)
    m.updated_at = now

    attachment_count = len(d.attachment_ids) + await _review_uploads(db, d)
    for recipient in await desk._recipients(db, m, version):
        await notify(
            db,
            type=NotificationType.DECISIONS_DECISION,
            recipient=recipient,
            context={
                "name": recipient.full_name
                if isinstance(recipient, User)
                else fields["author_name"],
                "title": fields["title"],
                "journal_name": fields["journal_name"],
                "number": fields["number"],
                "decision": t.name,
                "body": d.letter_text,
                "attachments": attachment_count,
            },
            journal_id=m.journal_id,
            link_path="/dashboard/submissions",
        )
    settings = await get_journal_settings(db, m.journal_id)
    title = await invitations._title(db, m, settings)
    for reviewer in await _round_reviewers(db, d):
        # Reviewer-facing: the outcome only, never the letter (leak path 5).
        await notify(
            db,
            type=NotificationType.DECISIONS_OUTCOME,
            recipient=reviewer,
            context={
                "name": reviewer.full_name,
                "journal_name": settings.name,
                "title": title,
                "decision": t.name,
            },
            journal_id=m.journal_id,
            link_path="/dashboard/reviews",
        )
    await db.commit()
    await db.refresh(d)
    return d
