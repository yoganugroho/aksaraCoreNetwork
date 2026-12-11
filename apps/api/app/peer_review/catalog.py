"""
What a review asks for and when reminders go out (SPEC-peer-review R3, R5;
decisions 5 and 7), kept as data. One form for the instance; changing the
reminder defaults is an "ask first" change in the spec.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class Recommendation:
    id: str  # also a `decisions` type (SPEC-decisions R1)
    name: str


RECOMMENDATIONS: tuple[Recommendation, ...] = (
    Recommendation("ACCEPT", "Accept"),
    Recommendation("MINOR_REVISION", "Minor revision"),
    Recommendation("MAJOR_REVISION", "Major revision"),
    Recommendation("REJECT", "Reject"),
)


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    # Ratings run from 1 (poor) to `scale` (excellent)
    scale: int = 5


QUESTIONS: tuple[Question, ...] = (
    Question("originality", "How original is the work?"),
    Question(
        "soundness",
        "Are the methods and analysis sound, and do they support the conclusions?",
    ),
    Question("clarity", "How clearly is it written and presented?"),
    Question("significance", "How significant is it for the field?"),
)


@dataclass(frozen=True)
class ReminderSchedule:
    """Decision 7: a review reminder 3 days before the due date and on it, then
    weekly while overdue, at most `review_reminders_cap` overdue ones."""

    invitation_reminder_after: timedelta = timedelta(days=3)
    invitation_expires_after: timedelta = timedelta(days=7)
    review_reminder_before_due: timedelta = timedelta(days=3)
    overdue_every: timedelta = timedelta(days=7)
    review_reminders_cap: int = 3
    # The editor is told when a review is this late
    editor_told_when_overdue_by: timedelta = timedelta(days=7)


REMINDERS = ReminderSchedule()
