"""
Reminders (SPEC-peer-review R3, task P5; criterion 7), with a frozen clock:
the invitation reminder on day 3 and expiry on day 7, review reminders before,
on and after the due date up to the cap, the editors' notices, and a second
run on the same day sending nothing. Real database (create_all).
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models import Notification
from app.models.contributor import Contributor
from app.models.editor_assignment import EditorAssignment
from app.models.journal import BlindMode, Journal
from app.models.manuscript import Manuscript
from app.models.manuscript_text import ManuscriptText
from app.models.manuscript_version import ManuscriptVersion
from app.models.review_assignment import ReviewAssignment
from app.models.review_round import ReviewRound
from app.models.user import User
from app.peer_review.invitations import PURPOSE
from app.peer_review.reminders import (
    next_review_reminder,
    review_points,
    send_reminders,
)
from app.services.action_tokens import (
    TokenInvalid,
    issue_action_token,
    peek_action_token,
)

T0 = datetime(2026, 11, 2, 9, 0, tzinfo=UTC)
DAY = timedelta(days=1)
CANARY_TITLE = "Canary Title On Engines"


# ── The schedule (no database) ────────────────────────────────────────────


def test_review_points_are_decision_7():
    due = T0
    assert review_points(due) == [
        due - 3 * DAY,
        due,
        due + 7 * DAY,
        due + 14 * DAY,
        due + 21 * DAY,
    ]


@pytest.mark.parametrize(
    ("offset_days", "sent", "expected"),
    [
        (-4, 0, None),
        (-3, 0, 0),  # 3 days before
        (-1, 1, None),  # already sent that one
        (0, 1, 1),  # the due date
        (0, 0, 1),  # a late run sends only the latest, not a backlog
        (7, 2, 2),  # a week overdue
        (13, 3, None),
        (21, 4, 4),  # the third overdue one: the cap
        (35, 5, None),
    ],
)
def test_next_review_reminder(offset_days, sent, expected):
    assert next_review_reminder(T0, sent, T0 + offset_days * DAY) == expected


# ── Runs against the database ─────────────────────────────────────────────


class World:
    pass


@pytest.fixture
async def world(db_session):
    w = World()
    w.db = db_session
    w.author = User(
        email="author@example.org", hashed_password="x", full_name="Ada Canary"
    )
    w.editor = User(
        email="editor@example.org", hashed_password="x", full_name="Ed Itor"
    )
    w.reviewer = User(
        email="reviewer@example.org", hashed_password="x", full_name="Rita Reviewer"
    )
    w.journal = Journal(
        name="Journal of Ecology",
        short_name="eco",
        primary_language="en",
        blind_mode=BlindMode.SINGLE_BLIND,
    )
    db_session.add_all([w.author, w.editor, w.reviewer, w.journal])
    await db_session.flush()
    w.m = Manuscript(
        owner_id=w.author.id,
        journal_id=w.journal.id,
        editorial_state="UNDER_REVIEW",
        number=3,
        file_path="",
        original_filename="",
    )
    db_session.add(w.m)
    await db_session.flush()
    v = ManuscriptVersion(manuscript_id=w.m.id, number=1, submitted_at=T0)
    db_session.add(v)
    await db_session.flush()
    w.round = ReviewRound(
        manuscript_id=w.m.id,
        version_id=v.id,
        number=1,
        blind_mode="SINGLE_BLIND",
        started_at=T0,
    )
    db_session.add_all(
        [
            w.round,
            ManuscriptText(manuscript_id=w.m.id, language="en", title=CANARY_TITLE),
            Contributor(manuscript_id=w.m.id, position=1, display_name="Ada Canary"),
            EditorAssignment(
                manuscript_id=w.m.id, user_id=w.editor.id, is_lead=True, assigned_at=T0
            ),
        ]
    )
    await db_session.commit()
    return w


async def _invited(w, at=T0):
    a = ReviewAssignment(
        round_id=w.round.id,
        invited_email="invitee@example.org",
        invited_name="Ivy Invitee",
        status="INVITED",
        invited_at=at,
    )
    w.db.add(a)
    await w.db.flush()
    token = issue_action_token(
        w.db,
        purpose=PURPOSE,
        subject_id=a.id,
        email=a.invited_email,
        expires_in=timedelta(days=7) - (datetime.now(UTC) - at),
    )
    await w.db.commit()
    return a, token


async def _accepted(w, due):
    a = ReviewAssignment(
        round_id=w.round.id,
        invited_email="reviewer@example.org",
        invited_name="Rita",
        status="ACCEPTED",
        user_id=w.reviewer.id,
        invited_at=T0,
        due_at=due,
    )
    w.db.add(a)
    await w.db.commit()
    return a


async def _notes(w):
    rows = await w.db.execute(
        select(
            Notification.type, Notification.recipient_email, Notification.body_text
        ).order_by(Notification.created_at)
    )
    return rows.all()


async def _fresh(w, a):
    return await w.db.get(ReviewAssignment, a.id, populate_existing=True)


async def test_invitation_reminder_on_day_3_then_expiry_on_day_7(world):
    w = world
    now = datetime.now(UTC)
    a, first = await _invited(w, at=now)

    assert (await send_reminders(w.db, now + 2 * DAY)).invitation_reminders == 0
    sent = await send_reminders(w.db, now + 3 * DAY)
    assert sent.invitation_reminders == 1
    assert (await _fresh(w, a)).reminders_sent == 1
    # The first link was replaced by the reminder's
    with pytest.raises(TokenInvalid):
        await peek_action_token(w.db, token=first, purpose=PURPOSE)
    # Same day again, and day 5: nothing new
    assert (await send_reminders(w.db, now + 3 * DAY)).invitation_reminders == 0
    assert (await send_reminders(w.db, now + 5 * DAY)).invitation_reminders == 0

    sent = await send_reminders(w.db, now + 7 * DAY)
    assert sent.expired == 1
    assert (await _fresh(w, a)).status == "EXPIRED"
    types = [(t, e) for t, e, _ in await _notes(w)]
    assert types == [
        ("peer_review.invitation_reminder", "invitee@example.org"),
        ("peer_review.invitation_expired", "editor@example.org"),
    ]
    assert (await send_reminders(w.db, now + 8 * DAY)).expired == 0


async def test_review_reminders_up_to_the_cap(world):
    w = world
    due = T0 + 21 * DAY
    a = await _accepted(w, due)
    plan = [
        (-4, 0, 0),
        (-3, 1, 0),
        (-3, 0, 0),  # second run the same day
        (-1, 0, 0),
        (0, 1, 0),
        (7, 1, 1),  # a week overdue: the editors are told
        (14, 1, 0),
        (21, 1, 0),
        (28, 0, 0),  # past the cap
    ]
    for offset, reminders, notices in plan:
        sent = await send_reminders(w.db, due + offset * DAY)
        assert (sent.review_reminders, sent.overdue_notices) == (
            reminders,
            notices,
        ), offset
    assert (await _fresh(w, a)).reminders_sent == 5
    notes = await _notes(w)
    assert [t for t, *_ in notes].count("peer_review.review_reminder") == 5
    assert [(t, e) for t, e, _ in notes if t == "peer_review.review_overdue"] == [
        ("peer_review.review_overdue", "editor@example.org")
    ]


async def test_reviewer_emails_carry_no_author_or_title(world):
    w = world
    now = datetime.now(UTC)
    await _invited(w, at=now)
    await _accepted(w, now)
    await send_reminders(w.db, now + 3 * DAY)
    reviewer_facing = [
        b
        for t, _, b in await _notes(w)
        if t
        in (
            "peer_review.invitation_reminder",
            "peer_review.review_reminder",
        )
    ]
    assert len(reviewer_facing) == 2
    for body in reviewer_facing:
        assert "Ada Canary" not in body and CANARY_TITLE not in body


async def test_closed_rounds_and_submitted_reviews_get_nothing(world):
    w = world
    await _accepted(w, T0)
    submitted = ReviewAssignment(
        round_id=w.round.id,
        invited_email="s@example.org",
        invited_name="S",
        status="SUBMITTED",
        user_id=w.editor.id,
        invited_at=T0,
        due_at=T0,
    )
    w.db.add(submitted)
    w.round.closed_at = T0
    await w.db.commit()
    sent = await send_reminders(w.db, T0 + 7 * DAY)
    assert (sent.review_reminders, sent.invitation_reminders, sent.expired) == (0, 0, 0)


async def test_an_editor_who_became_an_author_gets_no_reviewer_names(world):
    w = world
    now = datetime.now(UTC)
    w.db.add(
        Contributor(
            manuscript_id=w.m.id,
            position=2,
            display_name="Ed Itor",
            user_id=w.editor.id,
        )
    )
    await _invited(w, at=now)
    await _accepted(w, now)
    sent = await send_reminders(w.db, now + 7 * DAY)
    assert sent.expired == 1
    assert "editor@example.org" not in [to for _, to, _ in await _notes(w)]
