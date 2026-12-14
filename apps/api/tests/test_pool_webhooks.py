"""
ARN's signed webhooks (SPEC-pool-connector R6; task PC4), with a frozen
clock: the signature and timestamp checks, a repeated event (criterion 5),
another journal's secret (criterion 9), and what a handled event does.
Real database (create_all).
"""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models import DomainEvent
from app.models.pool import PoolEventSeen, PoolJob
from app.pool_connector import webhooks
from app.pool_connector.connections import connect
from app.workers import file_tasks

from .fake_arn import signed, wired
from .pool_world import build, client_for, open_round

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
TS = int(NOW.timestamp())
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
            response = await c.post(
                f"/manuscripts/{w.m.id}/rounds/1/pool-jobs", json=JOB
            )
            assert response.status_code == 201, response.text
            w.job_id = response.json()["id"]
            yield w


def url(w) -> str:
    return f"/pool/webhooks/{w.journal.id}"


async def deliver(w, body, *, secret=None, timestamp=TS, headers=None):
    raw, signed_headers = signed(
        secret or w.arn_journal.webhook_secret, body, timestamp
    )
    return await w.client.post(
        url(w), content=raw, headers={**signed_headers, **(headers or {})}
    )


async def job_status(db, w) -> str:
    job = await db.get(PoolJob, uuid.UUID(w.job_id), populate_existing=True)
    return job.status


def expired(w, event_id="evt_1"):
    return {
        "id": event_id,
        "type": "job.expired",
        "created_at": "2026-11-20T00:00:00Z",
        "job_id": w.job_id,
        "data": {"round": 1},
    }


def test_the_contracts_example_signature():
    """pool-api.yaml: secret whsec_test, timestamp 1763510400, body {"id":"evt_1"}."""
    assert webhooks.signature("whsec_test", "1763510400", b'{"id":"evt_1"}') == (
        "v1=623b1a665ae9eea734b4839f1faf7165a67404d4905ef0436c21b43d0f3d6603"
    )


async def test_a_signed_event_is_handled(world, db_session):
    response = await deliver(world, expired(world))
    assert (response.status_code, response.json()) == (200, {"handled": True})
    assert await job_status(db_session, world) == "EXPIRED"
    seen = await db_session.get(PoolEventSeen, "evt_1")
    assert (seen.journal_id, seen.type) == (world.journal.id, "job.expired")
    event = (
        await db_session.execute(
            select(DomainEvent).where(
                DomainEvent.type == "pool_connector.message.handled"
            )
        )
    ).scalar_one()
    assert event.payload == {"pool_job_id": world.job_id, "type": "job.expired"}


async def test_a_repeated_event_changes_nothing(world, db_session):
    """Criterion 5."""
    await deliver(world, expired(world))
    job = await db_session.get(PoolJob, uuid.UUID(world.job_id))
    job.status = "OPEN"  # as if something else moved it since
    await db_session.commit()
    again = await deliver(world, expired(world))
    assert (again.status_code, again.json()) == (200, {"handled": False})
    assert await job_status(db_session, world) == "OPEN"
    events = await db_session.scalars(
        select(DomainEvent).where(DomainEvent.type == "pool_connector.message.handled")
    )
    assert len(events.all()) == 1


@pytest.mark.parametrize(
    "case",
    ["bad_signature", "old", "future", "no_signature", "no_timestamp", "other_journal"],
)
async def test_a_refused_webhook_changes_nothing(world, db_session, case):
    body = expired(world)
    if case == "bad_signature":
        response = await deliver(world, body, secret="whsec_wrongsecret")
    elif case == "old":
        response = await deliver(world, body, timestamp=TS - 301)
    elif case == "future":
        response = await deliver(world, body, timestamp=TS + 301)
    elif case == "no_signature":
        response = await deliver(world, body, headers={"ARN-Signature": ""})
    elif case == "no_timestamp":
        response = await deliver(world, body, headers={"ARN-Timestamp": ""})
    else:
        # Criterion 9: signed with another journal's secret, sent to this path
        other = world.arn.add_journal("account-b", "Other", "MY")
        response = await deliver(world, body, secret=other.webhook_secret)
    assert response.status_code == 401
    assert await job_status(db_session, world) == "OPEN"
    assert await db_session.get(PoolEventSeen, "evt_1") is None


async def test_within_five_minutes_is_accepted(world, db_session):
    assert (await deliver(world, expired(world), timestamp=TS - 300)).status_code == 200


async def test_a_changed_body_fails_its_signature(world, db_session):
    raw, headers = signed(world.arn_journal.webhook_secret, expired(world), TS)
    tampered = raw.replace(b"job.expired", b"job.cancel ")
    response = await world.client.post(url(world), content=tampered, headers=headers)
    assert response.status_code == 401


async def test_the_header_id_must_be_the_bodys(world, db_session):
    response = await deliver(world, expired(world), headers={"ARN-Event-Id": "evt_9"})
    assert response.status_code == 400
    assert await db_session.get(PoolEventSeen, "evt_1") is None


async def test_an_unknown_or_disconnected_journal_is_refused(world, db_session):
    from app.pool_connector.connections import disconnect

    raw, headers = signed(world.arn_journal.webhook_secret, expired(world), TS)
    unknown = await world.client.post(
        f"/pool/webhooks/{uuid.uuid4()}", content=raw, headers=headers
    )
    assert unknown.status_code == 401
    await disconnect(db_session, world.journal.id)
    await db_session.commit()
    assert (await deliver(world, expired(world))).status_code == 401


async def test_an_event_for_another_journals_job_is_ignored(world, db_session):
    """Signed right, but about a job this journal doesn't have: noted, nothing
    else."""
    body = {**expired(world), "job_id": str(uuid.uuid4())}
    response = await deliver(world, body)
    assert response.json() == {"handled": True}
    assert await job_status(db_session, world) == "OPEN"
    events = await db_session.scalars(
        select(DomainEvent).where(DomainEvent.type == "pool_connector.message.handled")
    )
    assert events.all() == []


@pytest.mark.parametrize(
    ("type", "status"),
    [
        ("job.funded", "FUNDED"),
        ("job.expired", "EXPIRED"),
        ("job.cancelled", "CANCELLED"),
        ("application.received", "OPEN"),
        ("payout.sent", "OPEN"),
        ("dispute.opened", "OPEN"),
    ],
)
async def test_what_each_event_does_to_the_job(world, db_session, type, status):
    body = {**expired(world), "type": type}
    assert (await deliver(world, body)).status_code == 200
    assert await job_status(db_session, world) == status


async def test_an_unknown_type_is_ignored(world, db_session):
    body = {**expired(world), "type": "job.exploded"}
    assert (await deliver(world, body)).json() == {"handled": False}
    assert await db_session.get(PoolEventSeen, "evt_1") is None


async def test_the_flag_off_hides_the_webhook(world, db_session, monkeypatch):
    monkeypatch.setattr(settings, "feature_reviewer_pool", False)
    assert (await deliver(world, expired(world))).status_code == 404
    assert await job_status(db_session, world) == "OPEN"


async def test_a_rotated_secret_takes_over(world, db_session):
    fresh = world.arn.add_journal("account-a", "Journal of Ecology", "ID")
    await connect(
        db_session,
        world.journal.id,
        key=fresh.key,
        webhook_secret=fresh.webhook_secret,
        user_id=world.manager.id,
    )
    await db_session.commit()
    assert (await deliver(world, expired(world))).status_code == 401
    assert (
        await deliver(world, expired(world), secret=fresh.webhook_secret)
    ).status_code == 200
