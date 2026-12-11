"""
Reminders (SPEC-peer-review R3, task P5; decision 7), run once a day.

- An invitation not answered after 3 days gets a reminder; after 7 days it
  expires and the handling editors are told.
- An accepted review gets a reminder 3 days before the due date and on it,
  then one a week while overdue, at most `review_reminders_cap` of those.
  The editors are told when it is 7 days overdue.

Each step advances `reminders_sent`, so running twice sends nothing new, and
a late run sends only the latest reminder that is due, never a backlog.
Reviewer-facing emails carry no author fields (leak path 5).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings as app_settings
from app.events import Actor, emit
from app.journal_setup.service import get_journal_settings
from app.models.editor_assignment import EditorAssignment
from app.models.manuscript import Manuscript
from app.models.review_assignment import AssignmentStatus, ReviewAssignment
from app.models.review_round import ReviewRound
from app.models.user import User
from app.notifications.types import NotificationType
from app.peer_review.catalog import REMINDERS, ReminderSchedule
from app.peer_review.events import ASSIGNMENT_EXPIRED
from app.peer_review.invitations import PURPOSE
from app.services.action_tokens import issue_action_token, revoke_action_tokens
from app.services.notification_service import notify

S = AssignmentStatus


def review_points(
    due_at: datetime, schedule: ReminderSchedule = REMINDERS
) -> list[datetime]:
    """When review reminders are due: before, on the day, then weekly overdue."""
    points = [due_at - schedule.review_reminder_before_due, due_at]
    points += [
        due_at + schedule.overdue_every * k
        for k in range(1, schedule.review_reminders_cap + 1)
    ]
    return points


def next_review_reminder(
    due_at: datetime, sent: int, now: datetime, schedule: ReminderSchedule = REMINDERS
) -> int | None:
    """The index of the reminder to send now (the latest point passed), or None."""
    passed = [i for i, at in enumerate(review_points(due_at, schedule)) if at <= now]
    if not passed or passed[-1] < sent:
        return None
    return passed[-1]


@dataclass
class Sent:
    invitation_reminders: int = 0
    expired: int = 0
    review_reminders: int = 0
    overdue_notices: int = 0


async def _editors(db: AsyncSession, m: Manuscript) -> list[User]:
    rows = await db.execute(
        select(User)
        .join(EditorAssignment, EditorAssignment.user_id == User.id)
        .where(
            EditorAssignment.manuscript_id == m.id,
            EditorAssignment.removed_at.is_(None),
        )
    )
    return list(rows.scalars())


def _number(settings, m: Manuscript) -> str:
    return f"{settings.short_name.upper()}-{m.number:04d}" if m.number else ""


async def _invitation(
    db: AsyncSession, a: ReviewAssignment, m: Manuscript, now: datetime, out: Sent
) -> None:
    settings = await get_journal_settings(db, m.journal_id)
    expires = a.invited_at + REMINDERS.invitation_expires_after
    if now >= expires:
        await revoke_action_tokens(db, purpose=PURPOSE, subject_id=a.id)
        a.status = S.EXPIRED.value
        emit(
            db,
            ASSIGNMENT_EXPIRED,
            actor=Actor.system(),
            journal_id=m.journal_id,
            manuscript_id=m.id,
            payload={"assignment_id": a.id},
        )
        for editor in await _editors(db, m):
            await notify(
                db,
                type=NotificationType.PEER_REVIEW_INVITATION_EXPIRED,
                recipient=editor,
                context={
                    "name": editor.full_name,
                    "number": _number(settings, m),
                    "reviewer_name": a.invited_name,
                },
                journal_id=m.journal_id,
                link_path=f"/dashboard/journals/{m.journal_id}/submissions/{m.id}",
            )
        out.expired += 1
        return
    if (
        a.reminders_sent == 0
        and now >= a.invited_at + REMINDERS.invitation_reminder_after
    ):
        # Only the hash of the first link is stored, so the reminder carries a
        # new one, ending when the invitation does.
        await revoke_action_tokens(db, purpose=PURPOSE, subject_id=a.id)
        token = issue_action_token(
            db,
            purpose=PURPOSE,
            subject_id=a.id,
            email=a.invited_email,
            expires_in=expires - now,
        )
        await notify(
            db,
            type=NotificationType.PEER_REVIEW_INVITATION_REMINDER,
            recipient=a.invited_email,
            context={
                "name": a.invited_name,
                "journal_name": settings.name,
                "respond_by": expires.date().isoformat(),
                "respond_url": f"{app_settings.public_web_url}/review-invitation?token={token}",
            },
            journal_id=m.journal_id,
        )
        a.reminders_sent, a.last_reminded_at = 1, now
        out.invitation_reminders += 1


async def _review(
    db: AsyncSession, a: ReviewAssignment, m: Manuscript, now: datetime, out: Sent
) -> None:
    index = next_review_reminder(a.due_at, a.reminders_sent, now)
    if index is None:
        return
    settings = await get_journal_settings(db, m.journal_id)
    reviewer = await db.get(User, a.user_id)
    await notify(
        db,
        type=NotificationType.PEER_REVIEW_REVIEW_REMINDER,
        recipient=reviewer,
        context={
            "name": reviewer.full_name,
            "journal_name": settings.name,
            "due_date": a.due_at.date().isoformat(),
            "overdue": index >= 2,
        },
        journal_id=m.journal_id,
        link_path=f"/dashboard/reviews/{a.id}",
    )
    out.review_reminders += 1
    if index == 2:  # 7 days overdue: tell the editors once
        for editor in await _editors(db, m):
            await notify(
                db,
                type=NotificationType.PEER_REVIEW_REVIEW_OVERDUE,
                recipient=editor,
                context={
                    "name": editor.full_name,
                    "number": _number(settings, m),
                    "reviewer_name": reviewer.full_name,
                    "due_date": a.due_at.date().isoformat(),
                },
                journal_id=m.journal_id,
                link_path=f"/dashboard/journals/{m.journal_id}/submissions/{m.id}",
            )
        out.overdue_notices += 1
    a.reminders_sent, a.last_reminded_at = index + 1, now


async def send_reminders(db: AsyncSession, now: datetime | None = None) -> Sent:
    """One daily run over every open round's pending and accepted assignments."""
    now = now or datetime.now(UTC)
    out = Sent()
    rows = await db.execute(
        select(ReviewAssignment, Manuscript)
        .join(ReviewRound, ReviewRound.id == ReviewAssignment.round_id)
        .join(Manuscript, Manuscript.id == ReviewRound.manuscript_id)
        .where(
            ReviewRound.closed_at.is_(None),
            ReviewAssignment.status.in_([S.INVITED.value, S.ACCEPTED.value]),
        )
        .with_for_update(of=ReviewAssignment, skip_locked=True)
        .execution_options(populate_existing=True)
    )
    for a, m in rows.all():
        if a.status == S.INVITED.value:
            await _invitation(db, a, m, now, out)
        elif a.due_at is not None:
            await _review(db, a, m, now, out)
    await db.commit()
    return out
