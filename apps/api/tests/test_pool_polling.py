"""
Polling ARN's event queue (SPEC-pool-connector R6, criterion 6; task PC4):
the same handler as the webhook, each journal on its own key, a cursor that
moves on, and the same result whether an event came by webhook, by polling,
or both. Real database (create_all).
"""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.pool import JournalPoolConnection, PoolEventSeen, PoolJob
from app.pool_connector import webhooks
from app.pool_connector.connections import connect, disconnect
from app.workers import file_tasks

from .fake_arn import signed, wired
from .pool_world import build, client_for, open_round

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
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
    monkeypatch.setattr(webhooks, "now", lambda: NOW)


@pytest.fixture
async def world(db_session):
    w = await build(db_session)
    with wired(w.arn):
        async with await client_for(w, db_session) as c:
            w.client = c
            await open_round(w, c, db_session)
            w.jobs = []
            for _ in range(2):
                response = await c.post(
                    f"/manuscripts/{w.m.id}/rounds/1/pool-jobs", json=JOB
                )
                assert response.status_code == 201, response.text
                w.jobs.append(response.json()["id"])
            yield w


async def statuses(db, w) -> list[str]:
    out = []
    for job_id in w.jobs:
        job = await db.get(PoolJob, uuid.UUID(job_id), populate_existing=True)
        out.append(job.status)
    return out


async def cursor(db, w) -> str | None:
    row = await db.get(JournalPoolConnection, w.journal.id, populate_existing=True)
    return row.poll_cursor


async def test_polling_handles_the_queue(world, db_session):
    world.arn.event(world.arn_journal, "job.funded", world.jobs[0], {})
    world.arn.event(world.arn_journal, "job.expired", world.jobs[1], {"round": 1})
    result = await webhooks.poll_all(db_session)
    assert result == {"journals": 1, "events": 2, "failed": 0}
    assert await statuses(db_session, world) == ["FUNDED", "EXPIRED"]
    assert await cursor(db_session, world) == "evt_0002"
    # It asked with the journal's own key, from its cursor
    polls = [r for r in world.arn.requests if r.url.path.endswith("/events")]
    assert polls[-1].headers["authorization"] == f"Bearer {world.arn_journal.key}"
    # Again: nothing new, and it asks after the cursor
    assert (await webhooks.poll_all(db_session))["events"] == 0
    polls = [r for r in world.arn.requests if r.url.path.endswith("/events")]
    assert polls[-1].url.params["after"] == "evt_0002"


async def test_webhook_and_polling_give_the_same_result(world, db_session):
    """Criterion 6: an event delivered by webhook and then polled is handled
    once; one only polled is handled the same way."""
    first = world.arn.event(world.arn_journal, "job.funded", world.jobs[0], {})
    world.arn.event(world.arn_journal, "job.expired", world.jobs[1], {"round": 1})
    raw, headers = signed(world.arn_journal.webhook_secret, first, int(NOW.timestamp()))
    response = await world.client.post(
        f"/pool/webhooks/{world.journal.id}", content=raw, headers=headers
    )
    assert response.json() == {"handled": True}
    result = await webhooks.poll_all(db_session)
    assert result["events"] == 1  # only the one not delivered
    assert await statuses(db_session, world) == ["FUNDED", "EXPIRED"]
    seen = await db_session.scalars(select(PoolEventSeen.event_id))
    assert sorted(seen.all()) == ["evt_0001", "evt_0002"]


async def test_polling_pages_through_a_long_queue(world, db_session):
    for _ in range(150):
        world.arn.event(world.arn_journal, "application.received", world.jobs[0], {})
    result = await webhooks.poll_all(db_session)
    assert result["events"] == 150
    assert await cursor(db_session, world) == "evt_0150"


async def test_each_journal_is_polled_with_its_own_key(world, db_session):
    other = await build(db_session, journal_name="Jurnal Dua")
    other_arn = world.arn.add_journal("account-b", "Jurnal Dua", "MY")
    await connect(
        db_session,
        other.journal.id,
        key=other_arn.key,
        webhook_secret=other_arn.webhook_secret,
        user_id=other.manager.id,
    )
    await db_session.commit()
    world.arn.event(world.arn_journal, "job.funded", world.jobs[0], {})
    # The other account's queue names this journal's job: ignored there
    world.arn.event(other_arn, "job.expired", world.jobs[1], {"round": 1})
    result = await webhooks.poll_all(db_session)
    assert result == {"journals": 2, "events": 2, "failed": 0}
    assert await statuses(db_session, world) == ["FUNDED", "OPEN"]
    keys = {
        r.headers["authorization"]
        for r in world.arn.requests
        if r.url.path.endswith("/events")
    }
    assert keys == {f"Bearer {world.arn_journal.key}", f"Bearer {other_arn.key}"}


async def test_one_journals_failure_doesnt_stop_another(world, db_session):
    other = await build(db_session, journal_name="Jurnal Dua")
    other_arn = world.arn.add_journal("account-b", "Jurnal Dua", "MY")
    await connect(
        db_session,
        other.journal.id,
        key=other_arn.key,
        webhook_secret=other_arn.webhook_secret,
        user_id=other.manager.id,
    )
    await db_session.commit()
    world.arn.revoked.add(other_arn.key)
    world.arn.event(world.arn_journal, "job.funded", world.jobs[0], {})
    result = await webhooks.poll_all(db_session)
    assert (result["events"], result["failed"]) == (1, 1)
    assert (await statuses(db_session, world))[0] == "FUNDED"


async def test_a_disconnected_journal_isnt_polled(world, db_session):
    await disconnect(db_session, world.journal.id)
    await db_session.commit()
    world.arn.event(world.arn_journal, "job.funded", world.jobs[0], {})
    before = len(world.arn.requests)
    assert await webhooks.poll_all(db_session) == {
        "journals": 0,
        "events": 0,
        "failed": 0,
    }
    assert len(world.arn.requests) == before


async def test_the_flag_off_polls_nothing(world, db_session, monkeypatch):
    monkeypatch.setattr(settings, "feature_reviewer_pool", False)
    world.arn.event(world.arn_journal, "job.funded", world.jobs[0], {})
    before = len(world.arn.requests)
    assert (await webhooks.poll_all(db_session))["journals"] == 0
    assert len(world.arn.requests) == before


def test_polling_is_scheduled_every_five_minutes():
    from app.workers.celery_app import celery_app

    entry = celery_app.conf.beat_schedule["pool-connector-poll-events"]
    assert (entry["task"], entry["schedule"]) == (
        "app.workers.pool_tasks.poll_events",
        300.0,
    )
    import app.workers.pool_tasks  # noqa: F401

    assert "app.workers.pool_tasks.poll_events" in celery_app.tasks
