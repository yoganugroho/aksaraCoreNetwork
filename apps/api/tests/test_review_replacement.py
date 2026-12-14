"""
The one replacement review (SPEC-pool-connector R5, change to peer-review;
task PC7): a pool reviewer's submitted review reopened once, the first
frozen and visible to staff, and only the replacement counted for the
decision and releasable to the author. Real database (create_all).
"""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.decisions import service as decisions
from app.decisions.context import decision_context
from app.events import Actor
from app.models import DomainEvent
from app.models.review import Review
from app.models.review_assignment import ReviewAssignment
from app.models.review_round import ReviewerAlias, ReviewRound
from app.models.user import User
from app.peer_review import reviews
from app.workers import file_tasks

from .fake_arn import wired
from .pool_world import build, client_for, open_round

NOW = datetime.now(UTC)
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
    monkeypatch.setattr(
        file_tasks.process_review_copy, "apply_async", lambda *a, **k: None
    )


@pytest.fixture
async def world(db_session):
    """A pool reviewer who submitted a review in round 1."""
    w = await build(db_session)
    with wired(w.arn):
        async with await client_for(w, db_session) as c:
            w.client = c
            await open_round(w, c, db_session)
            posted = await c.post(f"/manuscripts/{w.m.id}/rounds/1/pool-jobs", json=JOB)
            assert posted.status_code == 201, posted.text
            rnd = (
                await db_session.execute(
                    select(ReviewRound).where(ReviewRound.manuscript_id == w.m.id)
                )
            ).scalar_one()
            w.reviewer = User(
                email="ana@uni.example",
                hashed_password="x",
                full_name="Ana Reviewer",
                is_verified=True,
            )
            db_session.add(w.reviewer)
            await db_session.flush()
            w.a = ReviewAssignment(
                round_id=rnd.id,
                invited_email=w.reviewer.email,
                invited_name="Ana Reviewer",
                user_id=w.reviewer.id,
                status="SUBMITTED",
                invited_at=NOW,
                due_at=NOW,
                pool_job_id=uuid.UUID(posted.json()["id"]),
            )
            db_session.add(w.a)
            await db_session.flush()
            db_session.add(
                ReviewerAlias(manuscript_id=w.m.id, user_id=w.reviewer.id, number=1)
            )
            w.first = Review(
                assignment_id=w.a.id,
                recommendation="MAJOR_REVISION",
                comments_to_author="First, thin review.",
                answers={},
                submitted_at=NOW,
            )
            db_session.add(w.first)
            await db_session.commit()
            yield w


async def reopen(db, w, reason="Please address the methods."):
    review = await reviews.reopen_for_replacement(
        db, w.a, reason=reason, actor=Actor.user(w.editor.id)
    )
    await db.commit()
    return review


async def test_reopening_freezes_the_first_and_opens_a_draft(world, db_session):
    new = await reopen(db_session, world)
    await db_session.refresh(world.first)
    assert world.first.replaced_by_id == new.id
    assert world.first.submitted_at is not None  # frozen as it was
    assert world.first.comments_to_author == "First, thin review."
    assert (new.submitted_at, new.recommendation) == (None, None)
    await db_session.refresh(world.a)
    assert (world.a.status, world.a.revision_reason) == (
        "ACCEPTED",
        "Please address the methods.",
    )
    event = (
        await db_session.execute(
            select(DomainEvent).where(DomainEvent.type == "peer_review.review.reopened")
        )
    ).scalar_one()
    assert event.payload == {"assignment_id": str(world.a.id)}


async def test_the_reviewer_writes_and_submits_the_replacement(world, db_session):
    await reopen(db_session, world)
    world.current = world.reviewer
    url = f"/reviews/assignments/{world.a.id}"
    portal = (await world.client.get(url)).json()
    assert portal["revision_reason"] == "Please address the methods."
    assert portal["review"] is None or portal["review"]["recommendation"] is None
    saved = await world.client.put(
        f"{url}/review",
        json={"recommendation": "MINOR_REVISION", "comments_to_author": "Better."},
    )
    assert saved.status_code == 200, saved.text
    assert (await world.client.post(f"{url}/submit")).status_code == 200
    await db_session.refresh(world.a)
    assert world.a.status == "SUBMITTED"
    rows = (
        (
            await db_session.execute(
                select(Review)
                .where(Review.assignment_id == world.a.id)
                .order_by(Review.created_at)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    assert [(r.comments_to_author, r.replaced_by_id is None) for r in rows] == [
        ("First, thin review.", False),
        ("Better.", True),
    ]


async def test_staff_see_both_the_first_marked_replaced(world, db_session):
    await reopen(db_session, world)
    world.current = world.editor
    found = (await world.client.get(f"/manuscripts/{world.m.id}/reviews")).json()
    assert sorted((r["replaced"], r["comments_to_author"] or "") for r in found) == [
        (False, ""),
        (True, "First, thin review."),
    ]


async def test_only_the_replacement_counts_for_the_decision(world, db_session):
    new = await reopen(db_session, world)
    new.recommendation, new.comments_to_author, new.submitted_at = (
        "ACCEPT",
        "Better.",
        NOW,
    )
    world.a.status = "SUBMITTED"
    await db_session.commit()
    eligible = await decisions._submitted_reviews(db_session, world.m)
    assert set(eligible) == {str(new.id)}
    # Including the first in a decision is refused
    with pytest.raises(Exception) as refused:
        decisions._included([str(world.first.id)], eligible)
    assert "included_review_ids" in str(refused.value.detail)
    context = await decision_context(db_session, world.m.id, world.editor)
    assert [r.review.id for r in context.reviews] == [new.id]
    assert context.recommendation_counts == [(1, {"ACCEPT": 1})]


async def test_only_once(world, db_session):
    new = await reopen(db_session, world)
    new.recommendation, new.submitted_at = "ACCEPT", NOW
    world.a.status = "SUBMITTED"
    await db_session.commit()
    with pytest.raises(Exception) as refused:
        await reopen(db_session, world)
    assert refused.value.detail["type"].endswith("/revision-already-used")


@pytest.mark.parametrize("case", ["not_pool", "not_submitted", "round_closed"])
async def test_when_it_cant_be_reopened(world, db_session, case):
    if case == "not_pool":
        world.a.pool_job_id = None
    elif case == "not_submitted":
        world.a.status = "ACCEPTED"
    else:
        rnd = await db_session.get(ReviewRound, world.a.round_id)
        rnd.closed_at = NOW
    await db_session.commit()
    with pytest.raises(Exception) as refused:
        await reopen(db_session, world)
    assert refused.value.status_code == 409
    await db_session.rollback()
    await db_session.refresh(world.first)
    assert world.first.replaced_by_id is None


async def test_the_database_keeps_one_current_review(world, db_session):
    db_session.add(Review(assignment_id=world.a.id, answers={}))
    with pytest.raises(IntegrityError):
        await db_session.flush()
