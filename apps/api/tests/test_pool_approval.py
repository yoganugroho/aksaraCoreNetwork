"""
Approval, revision, rejection, round 2 and cancelling (SPEC-pool-connector
R5; task PC8), against the fake ARN: each editor action is one call to ARN
(criterion 7), a round-2 re-invitation carries the job and approving it pays
the 20% (criterion 8), and the decision and assignment hooks queue the right
call. Real database (create_all).
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.decisions.events import DECISION_SENT
from app.models import ActorType, DomainEvent
from app.models.pool import PoolJob
from app.models.review import Review
from app.models.review_assignment import ReviewAssignment
from app.models.review_round import ReviewerAlias, ReviewRound
from app.models.user import User
from app.peer_review import reminders
from app.peer_review.events import (
    ASSIGNMENT_CANCELLED,
    ASSIGNMENT_DECLINED,
    ASSIGNMENT_EXPIRED,
)
from app.pool_connector import hooks, webhooks
from app.pool_connector.client import ArnError
from app.workers import pool_tasks

from .fake_arn import card, signed, wired
from .pool_world import build, client_for, open_round
from .queued_tasks import on_queued

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
EMAIL = "ana.reviewer@uni.example"
JOB = {
    "field": "social_sciences",
    "keywords": ["assessment"],
    "language": "en",
    "fee_cents": 2000,
    "deadline_days": 21,
}


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    monkeypatch.setattr(settings, "feature_reviewer_pool", True)
    monkeypatch.setattr(webhooks, "now", lambda: NOW)


@pytest.fixture
def queued(monkeypatch):
    """The ARN calls hooks queue, instead of Celery."""
    sent: list[tuple] = []
    on_queued(monkeypatch, pool_tasks.tell_arn, lambda *a: sent.append(a))
    return sent


@pytest.fixture
async def world(db_session):
    """A funded job whose reviewer submitted their round-1 review."""
    w = await build(db_session)
    with wired(w.arn):
        async with await client_for(w, db_session) as c:
            w.client = c
            await open_round(w, c, db_session)
            posted = await c.post(f"/manuscripts/{w.m.id}/rounds/1/pool-jobs", json=JOB)
            w.job_id = posted.json()["id"]
            ana = card("Ana Reviewer", "0000-0001-0000-0001")
            w.arn.applicants[w.job_id] = [ana]
            confirmed = await c.post(
                f"/manuscripts/{w.m.id}/rounds/1/pool-jobs/{w.job_id}/confirm",
                json={"reviewer_id": ana["reviewer_id"]},
            )
            assert confirmed.status_code == 200, confirmed.text
            event = w.arn.event(
                w.arn_journal,
                "job.funded",
                w.job_id,
                {
                    "round": 1,
                    "reviewer": {
                        "reviewer_id": ana["reviewer_id"],
                        "name": "Ana Reviewer",
                        "orcid": "0000-0001-0000-0001",
                        "email": EMAIL,
                    },
                },
            )
            raw, headers = signed(
                w.arn_journal.webhook_secret, event, int(NOW.timestamp())
            )
            funded = await c.post(
                f"/pool/webhooks/{w.journal.id}", content=raw, headers=headers
            )
            assert funded.json() == {"handled": True}
            w.a = (await db_session.execute(select(ReviewAssignment))).scalar_one()
            w.reviewer = await submit_as_reviewer(db_session, w, w.a)
            yield w


async def submit_as_reviewer(db, w, a, *, user=None) -> User:
    """The reviewer accepted and submitted (the portal's own tests cover how)."""
    user = user or User(
        email=EMAIL, hashed_password="x", full_name="Ana Reviewer", is_verified=True
    )
    if user.id is None:
        db.add(user)
        await db.flush()
        db.add(ReviewerAlias(manuscript_id=w.m.id, user_id=user.id, number=1))
    a.user_id, a.status, a.due_at = user.id, "SUBMITTED", NOW
    db.add(
        Review(
            assignment_id=a.id,
            recommendation="MINOR_REVISION",
            comments_to_author="Fine.",
            answers={},
            submitted_at=NOW,
        )
    )
    await db.commit()
    return user


def action(w, name, a=None) -> str:
    return f"/review-assignments/{(a or w.a).id}/pool/{name}"


def arn_calls(w, name=None) -> list[tuple]:
    return [c for c in w.arn.calls if name is None or c[0] == name]


# ----- Approve, revision, reject (criterion 7) -----


async def test_approving_is_one_call_to_arn(world, db_session):
    response = await world.client.post(action(world, "approve"), json={"rating": 4})
    assert response.status_code == 200, response.text
    assert arn_calls(world) == [("approve", world.job_id, {"round": 1, "rating": 4})]
    request = world.arn.requests[-1]
    assert request.headers["authorization"] == f"Bearer {world.arn_journal.key}"


async def test_approving_without_a_rating(world, db_session):
    await world.client.post(action(world, "approve"), json={})
    assert arn_calls(world) == [("approve", world.job_id, {"round": 1})]


@pytest.mark.parametrize("rating", [0, 6, "5"])
async def test_a_bad_rating_is_refused(world, db_session, rating):
    response = await world.client.post(
        action(world, "approve"), json={"rating": rating}
    )
    assert response.status_code == 422
    assert arn_calls(world) == []


async def test_asking_for_a_revision_reopens_the_review_and_tells_arn(
    world, db_session
):
    response = await world.client.post(
        action(world, "revision"), json={"reason": "Address the methods."}
    )
    assert response.status_code == 200, response.text
    assert arn_calls(world) == [
        (
            "revision-request",
            world.job_id,
            {"round": 1, "reason": "Address the methods."},
        )
    ]
    await db_session.refresh(world.a)
    assert (world.a.status, world.a.revision_reason) == (
        "ACCEPTED",
        "Address the methods.",
    )


async def test_the_editors_list_marks_the_pool_review(world, db_session):
    """What the round view needs to offer the pool actions (PC10)."""
    url = f"/manuscripts/{world.m.id}/rounds/1/invitations"
    (row,) = (await world.client.get(url)).json()
    assert (row["pool_job_id"], row["revision_reason"]) == (world.job_id, None)
    await world.client.post(action(world, "revision"), json={"reason": "More."})
    (row,) = (await world.client.get(url)).json()
    assert row["revision_reason"] == "More."


async def test_arn_refusing_the_revision_leaves_the_review_alone(world, db_session):
    world.arn.refuse["revision-request"] = (409, "revision_already_used")
    response = await world.client.post(action(world, "revision"), json={"reason": "x"})
    assert response.status_code == 409
    await db_session.refresh(world.a)
    assert world.a.status == "SUBMITTED"
    reviews = await db_session.scalars(
        select(Review).where(Review.assignment_id == world.a.id)
    )
    assert len(reviews.all()) == 1


async def test_rejecting_needs_the_revision_first(world, db_session):
    response = await world.client.post(action(world, "reject"), json={"reason": "No."})
    assert response.status_code == 409
    assert response.json()["detail"]["type"].endswith("/revision-first")
    assert arn_calls(world) == []


async def test_rejecting_the_replacement(world, db_session):
    await world.client.post(action(world, "revision"), json={"reason": "Methods."})
    # The reviewer submits the replacement
    current = (
        await db_session.execute(
            select(Review).where(
                Review.assignment_id == world.a.id, Review.replaced_by_id.is_(None)
            )
        )
    ).scalar_one()
    current.recommendation, current.submitted_at = "REJECT", NOW
    world.a.status = "SUBMITTED"
    await db_session.commit()
    world.arn.job_status[("reject-review", world.job_id)] = "cancelled"
    response = await world.client.post(
        action(world, "reject"), json={"reason": "Still thin."}
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "CANCELLED"
    assert arn_calls(world, "reject-review") == [
        ("reject-review", world.job_id, {"round": 1, "reason": "Still thin."})
    ]


async def test_actions_need_a_submitted_pool_review(world, db_session):
    world.a.status = "ACCEPTED"
    await db_session.commit()
    assert (
        await world.client.post(action(world, "approve"), json={})
    ).status_code == 409
    world.a.status, world.a.pool_job_id = "SUBMITTED", None
    await db_session.commit()
    response = await world.client.post(action(world, "approve"), json={})
    assert response.json()["detail"]["type"].endswith("/not-a-pool-review")
    assert arn_calls(world) == []


async def test_who_may_act(world, db_session):
    for who, code in ((world.other_editor, 404), (world.manager, 403)):
        world.current = who
        assert (
            await world.client.post(action(world, "approve"), json={})
        ).status_code == code
    world.current = world.eic
    assert (
        await world.client.post(action(world, "approve"), json={})
    ).status_code == 200


async def test_arn_unreachable_changes_nothing(world, db_session):
    world.arn.refuse["approve"] = (503, "unavailable")
    response = await world.client.post(action(world, "approve"), json={})
    assert response.status_code == 502


# ----- Round 2 (criterion 8) -----


async def round_two(w, db):
    rnd1 = await db.get(ReviewRound, w.a.round_id)
    rnd1.closed_at = NOW
    rnd2 = ReviewRound(
        manuscript_id=w.m.id,
        version_id=rnd1.version_id,
        number=2,
        blind_mode=rnd1.blind_mode,
        review_copy_file_id=rnd1.review_copy_file_id,
        started_at=NOW,
    )
    db.add(rnd2)
    await db.commit()
    return rnd2


async def test_a_round_two_reinvite_carries_the_job_and_pays_the_20_percent(
    world, db_session
):
    await round_two(world, db_session)
    invited = await world.client.post(
        f"/manuscripts/{world.m.id}/rounds/2/invitations",
        json={"email": EMAIL.upper(), "name": "Ana Reviewer"},
    )
    assert invited.status_code == 201, invited.text
    a2 = await db_session.get(ReviewAssignment, uuid.UUID(invited.json()["id"]))
    assert str(a2.pool_job_id) == world.job_id
    await submit_as_reviewer(db_session, world, a2, user=world.reviewer)
    response = await world.client.post(action(world, "approve", a2), json={"rating": 5})
    assert response.status_code == 200, response.text
    assert arn_calls(world) == [("approve", world.job_id, {"round": 2, "rating": 5})]


async def test_a_new_reviewer_in_round_two_is_not_a_pool_review(world, db_session):
    await round_two(world, db_session)
    invited = await world.client.post(
        f"/manuscripts/{world.m.id}/rounds/2/invitations",
        json={"email": "someone@uni.example", "name": "Someone"},
    )
    a2 = await db_session.get(ReviewAssignment, uuid.UUID(invited.json()["id"]))
    assert a2.pool_job_id is None


async def test_a_third_round_is_an_add_on(world, db_session):
    rnd2 = await round_two(world, db_session)
    rnd3 = ReviewRound(
        manuscript_id=world.m.id,
        version_id=rnd2.version_id,
        number=3,
        blind_mode=rnd2.blind_mode,
        review_copy_file_id=rnd2.review_copy_file_id,
        started_at=NOW,
    )
    db_session.add(rnd3)
    await db_session.flush()
    a3 = ReviewAssignment(
        round_id=rnd3.id,
        invited_email=EMAIL,
        invited_name="Ana",
        user_id=world.reviewer.id,
        status="SUBMITTED",
        invited_at=NOW,
        pool_job_id=uuid.UUID(world.job_id),
    )
    db_session.add(a3)
    await db_session.commit()
    response = await world.client.post(action(world, "approve", a3), json={})
    assert response.json()["detail"]["type"].endswith("/add-on-round")


# ----- Hooks: release-final and cancel -----


def domain_event(type, payload, manuscript_id=None) -> DomainEvent:
    return DomainEvent(
        id=uuid.uuid4(),
        type=type,
        manuscript_id=manuscript_id,
        actor_type=ActorType.SYSTEM,
        payload=payload,
    )


async def run_handler(db, fn, event) -> None:
    await db.run_sync(lambda s: fn(s, event))
    await db.commit()


@pytest.mark.parametrize(
    ("type", "released"),
    [
        ("ACCEPT", True),
        ("REJECT", True),
        ("MINOR_REVISION", False),
        ("MAJOR_REVISION", False),
    ],
)
async def test_a_decision_without_a_revision_releases_the_20_percent(
    world, db_session, queued, type, released
):
    event = domain_event(
        DECISION_SENT, {"decision_id": str(uuid.uuid4()), "type": type}, world.m.id
    )
    await run_handler(db_session, hooks.release_final, event)
    expected = [(str(world.journal.id), world.job_id, "release-final", None)]
    assert queued == (expected if released else [])


async def test_release_final_only_for_funded_jobs(world, db_session, queued):
    job = await db_session.get(PoolJob, uuid.UUID(world.job_id))
    job.status = "DONE"
    await db_session.commit()
    event = domain_event(
        DECISION_SENT, {"decision_id": str(uuid.uuid4()), "type": "ACCEPT"}, world.m.id
    )
    await run_handler(db_session, hooks.release_final, event)
    assert queued == []


@pytest.mark.parametrize(
    ("type", "reason"),
    [
        (ASSIGNMENT_CANCELLED, "editor"),
        (ASSIGNMENT_EXPIRED, "late"),
        (ASSIGNMENT_DECLINED, "abandoned"),
    ],
)
async def test_losing_the_pool_reviewer_cancels_the_job(
    world, db_session, queued, type, reason
):
    event = domain_event(type, {"assignment_id": str(world.a.id)})
    await run_handler(db_session, hooks.cancel_job, event)
    assert queued == [
        (str(world.journal.id), world.job_id, "cancel", {"reason": reason})
    ]


async def test_a_non_pool_assignment_or_the_flag_off_cancels_nothing(
    world, db_session, queued, monkeypatch
):
    world.a.pool_job_id = None
    await db_session.commit()
    event = domain_event(ASSIGNMENT_CANCELLED, {"assignment_id": str(world.a.id)})
    await run_handler(db_session, hooks.cancel_job, event)
    world.a.pool_job_id = uuid.UUID(world.job_id)
    await db_session.commit()
    monkeypatch.setattr(settings, "feature_reviewer_pool", False)
    await run_handler(db_session, hooks.cancel_job, event)
    assert queued == []


async def test_an_expired_invitation_emits_its_event(world, db_session):
    world.a.status, world.a.user_id = "INVITED", None
    world.a.invited_at = datetime.now(UTC) - timedelta(days=8)
    await db_session.commit()
    await reminders.send_reminders(db_session)
    await db_session.refresh(world.a)
    assert world.a.status == "EXPIRED"
    types = await db_session.scalars(select(DomainEvent.type))
    assert ASSIGNMENT_EXPIRED in types.all()


async def test_the_task_makes_the_call_and_follows_the_job(world, db_session):
    """`tell_arn`'s call, against the fake ARN."""
    world.arn.job_status[("release-final", world.job_id)] = "done"
    result = await pool_tasks.call_arn(
        db_session, str(world.journal.id), world.job_id, "release-final", None
    )
    assert result == "sent"
    assert arn_calls(world, "release-final") == [("release-final", world.job_id, None)]
    job = await db_session.get(PoolJob, uuid.UUID(world.job_id), populate_existing=True)
    assert job.status == "DONE"
    # A refusal (4xx) isn't retried; ARN unreachable is
    world.arn.refuse["cancel"] = (409, "invalid_state")
    assert (
        await pool_tasks.call_arn(
            db_session,
            str(world.journal.id),
            world.job_id,
            "cancel",
            {"reason": "editor"},
        )
        == "refused"
    )
    world.arn.refuse["cancel"] = (503, "unavailable")
    with pytest.raises(ArnError):
        await pool_tasks.call_arn(
            db_session,
            str(world.journal.id),
            world.job_id,
            "cancel",
            {"reason": "editor"},
        )


def test_arn_calls_are_retried_for_three_days(monkeypatch, caplog):
    async def unreachable(*args):
        raise ArnError("unavailable", "ARN is down", status=503)

    monkeypatch.setattr(pool_tasks, "_tell", unreachable)
    waits = []
    monkeypatch.setattr(
        pool_tasks.tell_arn,
        "retry",
        lambda exc, countdown: waits.append(countdown) or exc,
    )
    args = ("journal", "job", "release-final", None)
    for n in range(pool_tasks.tell_arn.max_retries):
        pool_tasks.tell_arn.apply(args=args, retries=n)
    assert waits[0] == 60 and max(waits) == 3600
    assert sum(waits) >= 3 * 24 * 3600
    assert "gave up" not in caplog.text

    pool_tasks.tell_arn.apply(args=args, retries=pool_tasks.tell_arn.max_retries)
    assert "gave up on release-final for job job" in caplog.text


async def test_the_whole_way_with_the_fake_arn(world, db_session):
    """Checkpoint B: post, confirm, fund (the fixture), review, approve,
    round 2, approve."""
    first = await world.client.post(action(world, "approve"), json={"rating": 4})
    assert first.status_code == 200, first.text
    await round_two(world, db_session)
    invited = await world.client.post(
        f"/manuscripts/{world.m.id}/rounds/2/invitations",
        json={"email": EMAIL, "name": "Ana Reviewer"},
    )
    assert invited.status_code == 201, invited.text
    a2 = await db_session.get(ReviewAssignment, uuid.UUID(invited.json()["id"]))
    await submit_as_reviewer(db_session, world, a2, user=world.reviewer)
    world.arn.job_status[("approve", world.job_id)] = "done"
    second = await world.client.post(action(world, "approve", a2), json={})
    assert second.json() == {"pool_job_id": world.job_id, "status": "DONE"}
    assert [(c[0], c[2]["round"]) for c in arn_calls(world)] == [
        ("approve", 1),
        ("approve", 2),
    ]
    paths = [r.url.path.removeprefix("/api/v1") for r in world.arn.requests]
    assert paths == [
        "/ping",
        "/jobs",
        f"/jobs/{world.job_id}/applicants",
        f"/jobs/{world.job_id}/confirm",
        f"/jobs/{world.job_id}/approve",
        f"/jobs/{world.job_id}/approve",
    ]
