"""
Free jobs and the manuscript's language (ARN contract 0.2.0), against the
fake ARN: a journal ARN allows posts a free job with no fee; confirming it
awaits the reviewer's acceptance, not funding; `job.accepted` invites the
reviewer as `job.funded` does; a decline (`job.cancelled`, reposted) opens
the job again. Real database (create_all).
"""

import json

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models import DomainEvent
from app.models.pool import PoolJob
from app.pool_connector import webhooks
from app.workers import file_tasks

from .fake_arn import card, wired
from .pool_world import build, client_for, open_round
from .test_pool_funding import (
    NOW,
    REVIEWER_EMAIL,
    assignments,
    confirm,
    deliver,
    funded_data,
    job_row,
    job_url,
)

FREE_JOB = {
    "field": "social_sciences",
    "keywords": ["assessment"],
    "language": "id",
    "free": True,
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
    w.arn_journal.free_jobs_allowed = True
    with wired(w.arn):
        async with await client_for(w, db_session) as c:
            w.client = c
            await open_round(w, c, db_session)
            w.posted = await c.post(
                f"/manuscripts/{w.m.id}/rounds/1/pool-jobs", json=FREE_JOB
            )
            assert w.posted.status_code == 201, w.posted.text
            w.job_id = w.posted.json()["id"]
            w.ana = card("Ana Reviewer", "0000-0001-0000-0001", free_jobs=True)
            w.budi = card("Budi Reviewer", "0000-0001-0000-0002", free_jobs=True)
            w.arn.applicants[w.job_id] = [w.ana, w.budi]
            yield w


async def test_a_free_job_is_posted_with_no_fee(world, db_session):
    body = world.posted.json()
    assert (body["free"], body["fee_cents"], body["language"]) == (True, None, "id")
    sent = json.loads(world.arn.requests[-1].content)
    assert sent["free"] is True and sent["language"] == "id"
    assert "fee_cents" not in sent
    event = (
        await db_session.execute(
            select(DomainEvent).where(DomainEvent.type == "pool_connector.job.posted")
        )
    ).scalar_one()
    assert (event.payload["free"], event.payload["fee_cents"]) == (True, 0)


async def test_a_journal_arn_doesnt_allow_cant(world, db_session):
    world.arn_journal.free_jobs_allowed = False
    response = await world.client.post(
        f"/manuscripts/{world.m.id}/rounds/1/pool-jobs", json=FREE_JOB
    )
    assert response.status_code == 422
    assert response.json()["detail"]["type"].endswith("/arn-free_jobs_not_allowed")
    assert len((await db_session.scalars(select(PoolJob))).all()) == 1


async def test_the_form_knows_free_jobs_are_allowed(world, db_session):
    response = await world.client.get(f"/journals/{world.journal.id}/pool/fields")
    assert response.json()["free_jobs_allowed"] is True


async def test_confirming_awaits_the_reviewers_acceptance(world, db_session):
    world.current = world.eic  # a payer: still nothing to pay
    response = await confirm(world)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["pay_url"], body["funding_deadline"]) == (
        "AWAITING_ACCEPTANCE",
        None,
        None,
    )
    assert body["acceptance_deadline"].startswith("2026-11-23")
    # An editor's retry is the same confirmation
    assert (await confirm(world)).status_code == 200
    assert await assignments(db_session) == []


async def test_acceptance_invites_the_reviewer(world, db_session):
    await confirm(world)
    await deliver(world, "job.accepted", {"reviewer": funded_data(world)["reviewer"]})
    job = await job_row(db_session, world)
    assert (job.status, job.acceptance_deadline) == ("ACCEPTED", None)
    (a,) = await assignments(db_session)
    assert (a.invited_email, str(a.pool_job_id)) == (REVIEWER_EMAIL, world.job_id)
    listed = await world.client.get(f"/manuscripts/{world.m.id}/rounds/1/invitations")
    assert listed.json()[0]["pool_job_free"] is True


async def test_a_decline_opens_the_job_again(world, db_session):
    await confirm(world)
    await deliver(
        world,
        "job.cancelled",
        {"reason": "reviewer_declined", "refunded": False, "reposted": True},
    )
    job = await job_row(db_session, world)
    assert (job.status, job.confirmed_reviewer_id, job.acceptance_deadline) == (
        "OPEN",
        None,
        None,
    )
    assert await assignments(db_session) == []
    # The editor confirms another applicant at once
    response = await confirm(world, world.budi)
    assert response.json()["status"] == "AWAITING_ACCEPTANCE"


async def test_a_reviewer_not_available_for_free_jobs(world, db_session):
    paid_only = card("Citra Reviewer", "0000-0001-0000-0003")
    world.arn.reviewers.append(paid_only)
    response = await world.client.post(
        job_url(world, "/invite"), json={"reviewer_id": paid_only["reviewer_id"]}
    )
    assert response.status_code == 409
    assert response.json()["detail"]["type"].endswith("/arn-not_available_for_free")
