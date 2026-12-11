"""
Invitations (SPEC-peer-review R2, task P3).

The editor invites by email; the email carries an action token valid for the
response window (decision 7) and is built from the invitee schema only (leak
path 5). The invitee accepts while signed in, or registers in the same step
with the invited address, which the link proves (decision 2). Accepting makes
them a REVIEWER of the journal, gives them the manuscript's stable alias
(decision 3) and sets the due date.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings as app_settings
from app.editorial_workflow.assignments import visible
from app.editorial_workflow.state import is_author, is_handling_editor
from app.events import Actor, emit
from app.files.review_copy import is_releasable
from app.journal_setup.service import JournalSettings, get_journal_settings
from app.models.contributor import Contributor
from app.models.file import File
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.manuscript_text import ManuscriptText
from app.models.review_assignment import AssignmentStatus, ReviewAssignment
from app.models.review_round import ReviewerAlias, ReviewRound
from app.models.reviewer_suggestion import ReviewerSuggestion
from app.models.user import User
from app.notifications.types import NotificationType
from app.peer_review.catalog import REMINDERS
from app.peer_review.events import (
    ASSIGNMENT_ACCEPTED,
    ASSIGNMENT_CANCELLED,
    ASSIGNMENT_DECLINED,
    ASSIGNMENT_EXTENDED,
    ASSIGNMENT_INVITED,
)
from app.services.action_tokens import (
    TokenInvalid,
    issue_action_token,
    peek_action_token,
    redeem_action_token,
    revoke_action_tokens,
)
from app.services.notification_service import notify
from app.submissions.service import problem

PURPOSE = "peer_review.invitation"
S = AssignmentStatus


# ── Who may act on invitations ──────────────────────────────────────────────


async def _editor_manuscript(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> Manuscript:
    """The handling editor or EIC of a manuscript they may see (R1, R2)."""
    m, roles = await visible(db, manuscript_id, user, lock=True)
    if RoleEnum.EDITOR_IN_CHIEF not in roles and not await is_handling_editor(
        db, m, user.id
    ):
        raise problem(
            403,
            "forbidden",
            "Forbidden",
            "Only the handling editor or editor-in-chief can do this",
        )
    return m


async def _assignment_for_editor(
    db: AsyncSession, assignment_id: uuid.UUID, user: User
) -> tuple[ReviewAssignment, ReviewRound, Manuscript]:
    a = await db.get(ReviewAssignment, assignment_id, populate_existing=True)
    if a is None:
        raise problem(404, "not-found", "Not Found", "No such invitation")
    rnd = await db.get(ReviewRound, a.round_id)
    m = await _editor_manuscript(db, rnd.manuscript_id, user)
    return a, rnd, m


def _emit(
    db: AsyncSession, type_: str, m: Manuscript, a: ReviewAssignment, actor: Actor
) -> None:
    # The assignment id is the event's assignment_key: a reviewer's timeline
    # shows only their own (events R6).
    emit(
        db,
        type_,
        actor=actor,
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"assignment_id": a.id},
    )


async def _title(db: AsyncSession, m: Manuscript, settings: JournalSettings) -> str:
    return (
        await db.execute(
            select(ManuscriptText.title).where(
                ManuscriptText.manuscript_id == m.id,
                ManuscriptText.language == settings.primary_language,
            )
        )
    ).scalar_one_or_none() or ""


async def _send(db: AsyncSession, m: Manuscript, a: ReviewAssignment) -> None:
    """The invitation email: invitee fields only (title, journal, time to review)."""
    settings = await get_journal_settings(db, m.journal_id)
    token = issue_action_token(
        db,
        purpose=PURPOSE,
        subject_id=a.id,
        email=a.invited_email,
        expires_in=REMINDERS.invitation_expires_after,
    )
    await notify(
        db,
        type=NotificationType.PEER_REVIEW_INVITATION,
        recipient=a.invited_email,
        context={
            "name": a.invited_name,
            "journal_name": settings.name,
            "title": await _title(db, m, settings),
            "review_days": settings.review_days,
            "editor_message": a.editor_message or "",
            "respond_url": f"{app_settings.public_web_url}/review-invitation?token={token}",
        },
        journal_id=m.journal_id,
    )


# ── The editor: invite, list, cancel, resend, extend ────────────────────────


async def _warnings(
    db: AsyncSession, m: Manuscript, email: str, name: str
) -> list[str]:
    """Reasons the editor must confirm before inviting (R2)."""
    out = []
    excluded = await db.execute(
        select(ReviewerSuggestion.name).where(
            ReviewerSuggestion.manuscript_id == m.id,
            ReviewerSuggestion.kind == "EXCLUDED",
            or_(
                func.lower(ReviewerSuggestion.email) == email.lower(),
                func.lower(ReviewerSuggestion.name) == name.strip().lower(),
            ),
        )
    )
    if excluded.first():
        out.append("The authors asked that this reviewer not be invited.")
    declined = await db.execute(
        select(ReviewAssignment.id)
        .join(ReviewRound, ReviewRound.id == ReviewAssignment.round_id)
        .where(
            ReviewRound.manuscript_id == m.id,
            func.lower(ReviewAssignment.invited_email) == email.lower(),
            ReviewAssignment.status == S.DECLINED.value,
        )
        .limit(1)
    )
    if declined.first():
        out.append("This reviewer declined an earlier invitation for this manuscript.")
    return out


async def _is_an_author_address(db: AsyncSession, m: Manuscript, email: str) -> bool:
    owner = await db.get(User, m.owner_id)
    if owner.email.lower() == email.lower():
        return True
    found = await db.execute(
        select(Contributor.id)
        .outerjoin(User, User.id == Contributor.user_id)
        .where(
            Contributor.manuscript_id == m.id,
            or_(
                func.lower(Contributor.email) == email.lower(),
                func.lower(User.email) == email.lower(),
            ),
        )
        .limit(1)
    )
    return found.first() is not None


async def _invitable(
    db: AsyncSession, m: Manuscript, rnd: ReviewRound, email: str
) -> None:
    """The rules no invitation skips, from the editor or the pool: an open
    round, a released review copy, and not an author's address."""
    if rnd.closed_at is not None:
        raise problem(
            409,
            "round-closed",
            "Round Closed",
            "Reopen the round to invite more reviewers",
        )
    copy = (
        await db.get(File, rnd.review_copy_file_id) if rnd.review_copy_file_id else None
    )
    if copy is None or not is_releasable(copy):
        raise problem(
            409,
            "review-copy-not-released",
            "Review Copy Not Released",
            "Confirm the review copy before inviting reviewers",
        )
    if await _is_an_author_address(db, m, email):
        raise problem(
            422,
            "author-cannot-review",
            "Author Can't Review",
            "An author of this manuscript can't review it",
        )


async def create_invitation(
    db: AsyncSession,
    m: Manuscript,
    rnd: ReviewRound,
    *,
    email: str,
    name: str,
    message: str | None,
    invited_by: uuid.UUID | None,
    actor: Actor,
    pool_job_id: uuid.UUID | None = None,
) -> ReviewAssignment:
    """Write the assignment, send the invitee email and emit the event, in the
    caller's transaction. Checked by `_invitable` first."""
    a = ReviewAssignment(
        id=uuid.uuid4(),
        round_id=rnd.id,
        invited_email=email,
        invited_name=name.strip(),
        status=S.INVITED.value,
        invited_by=invited_by,
        invited_at=datetime.now(UTC),
        editor_message=(message or "").strip() or None,
        pool_job_id=pool_job_id,
    )
    try:
        async with db.begin_nested():
            db.add(a)
    except IntegrityError:
        raise problem(
            409,
            "already-invited",
            "Already Invited",
            "This address already has an invitation in this round",
        ) from None
    await _send(db, m, a)
    _emit(db, ASSIGNMENT_INVITED, m, a, actor)
    return a


async def _earlier_pool_job(
    db: AsyncSession, m: Manuscript, email: str
) -> uuid.UUID | None:
    """Re-inviting a pool reviewer in a later round: the invitation carries
    their job, so approving that review pays its part
    (SPEC-pool-connector R5)."""
    return await db.scalar(
        select(ReviewAssignment.pool_job_id)
        .join(ReviewRound, ReviewRound.id == ReviewAssignment.round_id)
        .where(
            ReviewRound.manuscript_id == m.id,
            func.lower(ReviewAssignment.invited_email) == email.lower(),
            ReviewAssignment.pool_job_id.is_not(None),
        )
        .order_by(ReviewRound.number.desc())
        .limit(1)
    )


async def assignment_for_editor(
    db: AsyncSession, assignment_id: uuid.UUID, user: User
) -> tuple[ReviewAssignment, ReviewRound, Manuscript]:
    """An assignment of a manuscript the user handles (or EIC), or 404/403."""
    return await _assignment_for_editor(db, assignment_id, user)


async def invite(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    number: int,
    user: User,
    *,
    email: str,
    name: str,
    message: str | None,
    confirm: bool,
) -> ReviewAssignment:
    m = await _editor_manuscript(db, manuscript_id, user)
    rnd = (
        await db.execute(
            select(ReviewRound).where(
                ReviewRound.manuscript_id == m.id, ReviewRound.number == number
            )
        )
    ).scalar_one_or_none()
    if rnd is None:
        raise problem(404, "not-found", "Not Found", "No such review round")
    email = email.strip()
    await _invitable(db, m, rnd, email)
    warnings = await _warnings(db, m, email, name)
    if warnings and not confirm:
        exc = problem(409, "confirm-needed", "Please Confirm", " ".join(warnings))
        exc.detail["warnings"] = warnings
        raise exc
    a = await create_invitation(
        db,
        m,
        rnd,
        email=email,
        name=name,
        message=message,
        invited_by=user.id,
        actor=Actor.user(user.id),
        pool_job_id=await _earlier_pool_job(db, m, email),
    )
    await db.commit()
    await db.refresh(a)
    return a


async def invite_from_pool(
    db: AsyncSession,
    rnd: ReviewRound,
    *,
    email: str,
    name: str,
    pool_job_id: uuid.UUID,
    invited_by: uuid.UUID | None,
) -> ReviewAssignment:
    """The pool reviewer ARN says is funded (SPEC-pool-connector R4): the
    editor chose them when confirming, so the excluded-list warnings were
    seen then; the rules every invitation keeps still apply. In the caller's
    transaction."""
    m = await db.get(Manuscript, rnd.manuscript_id)
    email = email.strip()
    await _invitable(db, m, rnd, email)
    return await create_invitation(
        db,
        m,
        rnd,
        email=email,
        name=name,
        message=None,
        invited_by=invited_by,
        actor=Actor.system(),
        pool_job_id=pool_job_id,
    )


async def list_invitations(
    db: AsyncSession, manuscript_id: uuid.UUID, number: int, user: User
) -> list[tuple[ReviewAssignment, int | None]]:
    """The round's assignments with the reviewer's alias number, for the editor."""
    m = await _editor_manuscript(db, manuscript_id, user)
    rows = await db.execute(
        select(ReviewAssignment, ReviewerAlias.number)
        .join(ReviewRound, ReviewRound.id == ReviewAssignment.round_id)
        .outerjoin(
            ReviewerAlias,
            (ReviewerAlias.manuscript_id == ReviewRound.manuscript_id)
            & (ReviewerAlias.user_id == ReviewAssignment.user_id),
        )
        .where(ReviewRound.manuscript_id == m.id, ReviewRound.number == number)
        .order_by(ReviewAssignment.invited_at)
        .execution_options(populate_existing=True)
    )
    return [tuple(row) for row in rows.all()]


async def cancel(
    db: AsyncSession, assignment_id: uuid.UUID, user: User
) -> ReviewAssignment:
    a, _, m = await _assignment_for_editor(db, assignment_id, user)
    if a.status not in (S.INVITED.value, S.ACCEPTED.value):
        raise problem(
            409,
            "not-cancellable",
            "Can't Cancel",
            f"An invitation that is {a.status.lower()} can't be cancelled",
        )
    await revoke_action_tokens(db, purpose=PURPOSE, subject_id=a.id)
    a.status = S.CANCELLED.value
    _emit(db, ASSIGNMENT_CANCELLED, m, a, Actor.user(user.id))
    await db.commit()
    return a


async def resend(
    db: AsyncSession, assignment_id: uuid.UUID, user: User
) -> ReviewAssignment:
    a, _, m = await _assignment_for_editor(db, assignment_id, user)
    if a.status != S.INVITED.value:
        raise problem(
            409,
            "not-pending",
            "Not Pending",
            "Only an invitation still waiting for an answer can be resent",
        )
    await revoke_action_tokens(db, purpose=PURPOSE, subject_id=a.id)
    a.invited_at, a.reminders_sent, a.last_reminded_at = datetime.now(UTC), 0, None
    await _send(db, m, a)
    await db.commit()
    return a


async def extend(
    db: AsyncSession, assignment_id: uuid.UUID, user: User, due_at: datetime
) -> ReviewAssignment:
    a, _, m = await _assignment_for_editor(db, assignment_id, user)
    if a.status != S.ACCEPTED.value:
        raise problem(
            409,
            "not-accepted",
            "Not Accepted",
            "Only an accepted review has a due date to change",
        )
    if due_at <= datetime.now(UTC):
        raise problem(
            422, "validation", "Invalid Date", "Pick a due date in the future"
        )
    a.due_at, a.reminders_sent = due_at, 0
    _emit(db, ASSIGNMENT_EXTENDED, m, a, Actor.user(user.id))
    await db.commit()
    return a


# ── The invitee: look, accept, decline ──────────────────────────────────────


async def _pending(
    db: AsyncSession, token: str, *, redeem: bool
) -> tuple[ReviewAssignment, Manuscript]:
    row = await (redeem_action_token if redeem else peek_action_token)(
        db, token=token, purpose=PURPOSE
    )
    a = await db.get(ReviewAssignment, row.subject_id, populate_existing=True)
    rnd = await db.get(ReviewRound, a.round_id) if a else None
    if a is None or a.status != S.INVITED.value or rnd.closed_at is not None:
        raise TokenInvalid
    return a, await db.get(Manuscript, rnd.manuscript_id)


async def peek(db: AsyncSession, token: str) -> dict:
    """The invitee schema (leak path 1): journal, title, abstract, the time to
    review and the editor's message. Nothing about the authors."""
    a, m = await _pending(db, token, redeem=False)
    settings = await get_journal_settings(db, m.journal_id)
    text = (
        await db.execute(
            select(ManuscriptText).where(
                ManuscriptText.manuscript_id == m.id,
                ManuscriptText.language == settings.primary_language,
            )
        )
    ).scalar_one_or_none()
    return {
        "invited_name": a.invited_name,
        "invited_email": a.invited_email,
        "journal_name": settings.name,
        "title": text.title if text else "",
        "abstract": text.abstract if text else "",
        "review_days": settings.review_days,
        "editor_message": a.editor_message,
    }


async def _alias(db: AsyncSession, m: Manuscript, user_id: uuid.UUID) -> int:
    """The reviewer's stable number on this manuscript (decision 3)."""
    found = await db.scalar(
        select(ReviewerAlias.number).where(
            ReviewerAlias.manuscript_id == m.id, ReviewerAlias.user_id == user_id
        )
    )
    if found:
        return found
    number = (
        await db.scalar(
            select(func.coalesce(func.max(ReviewerAlias.number), 0)).where(
                ReviewerAlias.manuscript_id == m.id
            )
        )
    ) + 1
    db.add(ReviewerAlias(manuscript_id=m.id, user_id=user_id, number=number))
    await db.flush()
    return number


async def accept(
    db: AsyncSession, token: str, user: User
) -> tuple[ReviewAssignment, int]:
    """Accept as `user` (signed in, verified). Returns the assignment and alias number."""
    a, m = await _pending(db, token, redeem=True)
    if await is_author(db, m, user.id):
        raise problem(
            422,
            "author-cannot-review",
            "Author Can't Review",
            "An author of this manuscript can't review it",
        )
    already = await db.execute(
        select(ReviewAssignment.id)
        .where(
            ReviewAssignment.round_id == a.round_id,
            ReviewAssignment.user_id == user.id,
            ReviewAssignment.status.in_([S.ACCEPTED.value, S.SUBMITTED.value]),
        )
        .limit(1)
    )
    if already.first():
        raise problem(
            409,
            "already-reviewing",
            "Already Reviewing",
            "You are already reviewing this manuscript",
        )

    settings = await get_journal_settings(db, m.journal_id)
    now = datetime.now(UTC)
    a.status, a.user_id, a.responded_at = S.ACCEPTED.value, user.id, now
    a.due_at = now + timedelta(days=settings.review_days)
    member = await db.execute(
        select(JournalMembership.id).where(
            JournalMembership.user_id == user.id,
            JournalMembership.journal_id == m.journal_id,
            JournalMembership.role == RoleEnum.REVIEWER,
        )
    )
    if member.first() is None:
        db.add(
            JournalMembership(
                user_id=user.id, journal_id=m.journal_id, role=RoleEnum.REVIEWER
            )
        )
    alias = await _alias(db, m, user.id)
    _emit(db, ASSIGNMENT_ACCEPTED, m, a, Actor.user(user.id))
    await db.commit()
    await db.refresh(a)
    return a, alias


async def decline(
    db: AsyncSession, token: str, reason: str | None, alternate: str | None
) -> None:
    a, m = await _pending(db, token, redeem=True)
    a.status, a.responded_at = S.DECLINED.value, datetime.now(UTC)
    a.decline_reason = (reason or "").strip() or None
    a.suggested_alternate = (alternate or "").strip() or None
    _emit(db, ASSIGNMENT_DECLINED, m, a, Actor.system())
    await db.commit()


async def invited_email(db: AsyncSession, token: str) -> str:
    """For registering in the same step: the address the link was sent to."""
    a, _ = await _pending(db, token, redeem=False)
    return a.invited_email
