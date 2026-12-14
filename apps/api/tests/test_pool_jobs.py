"""
Posting a job to ARN (SPEC-pool-connector R2; task PC3), against the fake
ARN: who may post, what the request to ARN is, the row and the event, and
what ARN or the round can refuse. Real database (create_all).
"""

import json
import uuid

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models import DomainEvent
from app.models.contributor import Contributor
from app.models.pool import PoolJob
from app.workers import file_tasks

from .fake_arn import BASE_URL, wired
from .pool_world import build, client_for, open_round

JOB = {
    "field": "social_sciences",
    "keywords": ["higher education", "assessment"],
    "language": "en",
    "fee_cents": 2500,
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
    w = await build(db_session)
    with wired(w.arn):
        yield w


@pytest.fixture
async def client(world, db_session):
    async with await client_for(world, db_session) as c:
        yield c


def url(w, n=1) -> str:
    return f"/manuscripts/{w.m.id}/rounds/{n}/pool-jobs"


async def test_the_handling_editor_posts_a_job(world, client, db_session):
    await open_round(world, client, db_session)
    response = await client.post(url(world), json=JOB)
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["status"], body["country"], body["fee_cents"]) == ("OPEN", "ID", 2500)
    # ARN got the listing, and only the listing, with the journal's key
    ping, post = world.arn.requests
    assert ping.url == f"{BASE_URL}/api/v1/ping"
    assert post.url == f"{BASE_URL}/api/v1/jobs"
    assert post.headers["authorization"] == f"Bearer {world.arn_journal.key}"
    assert json.loads(post.content) == {
        "job_id": body["id"],
        **{
            k: JOB[k]
            for k in ("field", "keywords", "language", "fee_cents", "deadline_days")
        },
        "country": "ID",
    }
    job = await db_session.get(PoolJob, uuid.UUID(body["id"]))
    assert (job.journal_id, job.posted_by) == (world.journal.id, world.editor.id)
    event = (
        await db_session.execute(
            select(DomainEvent).where(DomainEvent.type == "pool_connector.job.posted")
        )
    ).scalar_one()
    assert event.payload == {
        "pool_job_id": body["id"],
        "round_id": body["round_id"],
        "free": False,
        "fee_cents": 2500,
        "deadline_days": 21,
    }
    assert event.manuscript_id == world.m.id


async def test_the_editor_in_chief_may_post_too(world, client, db_session):
    await open_round(world, client, db_session)
    world.current = world.eic
    assert (await client.post(url(world), json=JOB)).status_code == 201


async def test_a_round_can_have_several_jobs(world, client, db_session):
    await open_round(world, client, db_session)
    for _ in range(2):
        assert (await client.post(url(world), json=JOB)).status_code == 201
    assert len((await db_session.scalars(select(PoolJob))).all()) == 2


async def test_another_editor_or_the_manager_cant(world, client, db_session):
    await open_round(world, client, db_session)
    world.current = world.other_editor
    assert (await client.post(url(world), json=JOB)).status_code == 404
    world.current = world.manager
    assert (await client.post(url(world), json=JOB)).status_code == 403
    assert world.arn.requests == []


async def test_an_editor_who_is_an_author_is_refused(world, client, db_session):
    await open_round(world, client, db_session)
    db_session.add(
        Contributor(
            manuscript_id=world.m.id,
            position=2,
            display_name="Editor Too",
            email="editor@example.org",
            user_id=world.editor.id,
        )
    )
    await db_session.commit()
    assert (await client.post(url(world), json=JOB)).status_code == 404
    assert world.arn.requests == []


@pytest.mark.parametrize(
    "change",
    [
        {"fee_cents": 1999},
        {"fee_cents": None},
        {"free": True},
        {"language": "English"},
        {"language": None},
        {"keywords": []},
        {"keywords": ["a", "b", "c", "d", "e", "f"]},
        {"keywords": ["same", "Same"]},
        {"keywords": ["x"]},
        {"field": "Social Sciences"},
        {"deadline_days": 0},
        {"title": "On Engines"},
        {"country": "ID"},
    ],
)
async def test_a_bad_job_is_refused_before_arn(world, client, db_session, change):
    await open_round(world, client, db_session)
    response = await client.post(url(world), json={**JOB, **change})
    assert response.status_code == 422
    assert world.arn.requests == []


async def test_no_round_or_a_closed_one(world, client, db_session):
    assert (await client.post(url(world), json=JOB)).status_code == 404
    await open_round(world, client, db_session)
    closed = await client.post(
        f"/manuscripts/{world.m.id}/rounds/1/close", json={"reason": "Enough."}
    )
    assert closed.status_code == 200, closed.text
    response = await client.post(url(world), json=JOB)
    assert response.status_code == 409
    assert response.json()["detail"]["type"].endswith("/round-closed")


async def test_the_review_copy_must_be_released(world, client, db_session):
    response = await client.post(f"/manuscripts/{world.m.id}/rounds")
    assert response.status_code == 201
    response = await client.post(url(world), json=JOB)
    assert response.status_code == 409
    assert response.json()["detail"]["type"].endswith("/review-copy-not-released")
    assert world.arn.requests == []


async def test_a_journal_not_connected(world, client, db_session):
    await open_round(world, client, db_session)
    from app.pool_connector import connections

    await connections.disconnect(db_session, world.journal.id)
    await db_session.commit()
    response = await client.post(url(world), json=JOB)
    assert response.status_code == 409
    assert response.json()["detail"]["type"].endswith("/pool-not-connected")


async def test_arn_refusing_writes_nothing(world, client, db_session):
    await open_round(world, client, db_session)
    world.arn.revoked.add(world.arn_journal.key)
    response = await client.post(url(world), json=JOB)
    assert response.status_code == 502
    assert (await db_session.scalars(select(PoolJob))).all() == []


async def test_the_flag_off_hides_it(world, client, db_session, monkeypatch):
    await open_round(world, client, db_session)
    monkeypatch.setattr(settings, "feature_reviewer_pool", False)
    assert (await client.post(url(world), json=JOB)).status_code == 404
