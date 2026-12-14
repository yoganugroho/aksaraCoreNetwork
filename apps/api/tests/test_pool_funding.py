"""
Confirming a pool reviewer and funding (SPEC-pool-connector R4; task PC6),
against the fake ARN: confirm and its refusals, who sees "Pay on ARN", and
that the reviewer is invited through peer-review only once ARN says the job
is funded (criterion 4). Real database (create_all).
"""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models import DomainEvent, Notification
from app.models.pool import PoolJob
from app.models.review_assignment import ReviewAssignment
from app.models.reviewer_suggestion import ReviewerSuggestion
from app.pool_connector import webhooks
from app.workers import file_tasks

from .fake_arn import card, signed, wired
from .pool_world import build, client_for, open_round

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
AUTHOR_ORCID = "0000-0002-1825-0097"
REVIEWER_EMAIL = "ana.reviewer@uni.example"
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
    w = await build(db_session, author_orcid=AUTHOR_ORCID)
    with wired(w.arn):
        async with await client_for(w, db_session) as c:
            w.client = c
            await open_round(w, c, db_session)
            response = await c.post(
                f"/manuscripts/{w.m.id}/rounds/1/pool-jobs", json=JOB
            )
            assert response.status_code == 201, response.text
            w.job_id = response.json()["id"]
            w.ana = card("Ana Reviewer", "0000-0001-0000-0001")
            w.arn.applicants[w.job_id] = [w.ana]
            yield w


def job_url(w, suffix="") -> str:
    return f"/manuscripts/{w.m.id}/rounds/1/pool-jobs/{w.job_id}{suffix}"


async def confirm(w, who=None, **body):
    return await w.client.post(
        job_url(w, "/confirm"),
        json={"reviewer_id": (who or w.ana)["reviewer_id"], **body},
    )


async def deliver(w, type, data, event_id=None):
    body = w.arn.event(w.arn_journal, type, w.job_id, data)
    if event_id:
        body["id"] = event_id
    raw, headers = signed(w.arn_journal.webhook_secret, body, int(NOW.timestamp()))
    response = await w.client.post(
        f"/pool/webhooks/{w.journal.id}", content=raw, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def funded_data(w, email=REVIEWER_EMAIL):
    return {
        "round": 1,
        "reviewer": {
            "reviewer_id": w.ana["reviewer_id"],
            "name": "Ana Reviewer",
            "orcid": "0000-0001-0000-0001",
            "email": email,
        },
    }


async def assignments(db) -> list[ReviewAssignment]:
    rows = await db.scalars(
        select(ReviewAssignment).execution_options(populate_existing=True)
    )
    return list(rows)


async def job_row(db, w) -> PoolJob:
    return await db.get(PoolJob, uuid.UUID(w.job_id), populate_existing=True)


async def event_types(db) -> list[str]:
    return list(
        await db.scalars(select(DomainEvent.type).order_by(DomainEvent.created_at))
    )


# ----- Confirming -----


async def test_confirming_awaits_funding(world, db_session):
    response = await confirm(world)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["confirmed_name"], body["confirmed_orcid"]) == (
        "AWAITING_FUNDING",
        "Ana Reviewer",
        "0000-0001-0000-0001",
    )
    assert body["funding_deadline"].startswith("2026-11-23")
    # The handling editor (an associate editor) doesn't see the pay link
    assert body["pay_url"] is None
    request = world.arn.requests[-1]
    assert request.url.path == f"/api/v1/jobs/{world.job_id}/confirm"
    assert world.arn.confirmed == {world.job_id: world.ana["reviewer_id"]}
    assert (await job_row(db_session, world)).confirmed_by == world.editor.id
    assert "pool_connector.job.confirmed" in await event_types(db_session)


async def test_pay_on_arn_is_for_the_manager_and_the_eic(world, db_session):
    await confirm(world)
    url = f"/manuscripts/{world.m.id}/rounds/1/pool-jobs"
    pay = f"https://arn.test/publisher/pay/{world.job_id}"
    for who, expected in (
        (world.manager, pay),
        (world.eic, pay),
        (world.editor, None),
    ):
        world.current = who
        [job] = (await world.client.get(url)).json()
        assert job["pay_url"] == expected, who.email
    world.current = world.other_editor
    assert (await world.client.get(url)).status_code == 404


async def test_before_funding_the_reviewer_gets_nothing(world, db_session):
    """Criterion 4: no assignment (so no review copy) and no email."""
    await confirm(world)
    assert await assignments(db_session) == []
    notes = await db_session.scalars(select(Notification.recipient_email))
    assert REVIEWER_EMAIL not in notes.all()


async def test_confirming_again_is_a_retry(world, db_session):
    await confirm(world)
    calls = len(world.arn.requests)
    again = await confirm(world)
    assert again.status_code == 200
    assert len(world.arn.requests) == calls
    other = card("Ben", "0000-0001-0000-0002")
    world.arn.applicants[world.job_id].append(other)
    response = await confirm(world, other)
    assert response.status_code == 409
    assert response.json()["detail"]["type"].endswith("/job-not-open")


async def test_only_an_applicant_can_be_confirmed(world, db_session):
    response = await confirm(world, card("Stranger", "0000-0009-0000-0009"))
    assert response.status_code == 409
    assert response.json()["detail"]["type"].endswith("/not-an-applicant")
    assert world.arn.confirmed == {}


async def test_an_author_cant_be_confirmed(world, db_session):
    """Criterion 3."""
    author = card("Ada Author", AUTHOR_ORCID)
    world.arn.applicants[world.job_id] = [author]
    response = await confirm(world, author)
    assert response.status_code == 422
    assert response.json()["detail"]["type"].endswith("/author-cannot-review")
    assert world.arn.confirmed == {}
    assert (await job_row(db_session, world)).status == "OPEN"


async def test_an_excluded_reviewer_needs_the_editors_confirmation(world, db_session):
    db_session.add(
        ReviewerSuggestion(
            manuscript_id=world.m.id, kind="EXCLUDED", name="Ana Reviewer"
        )
    )
    await db_session.commit()
    response = await confirm(world)
    assert response.status_code == 409
    assert response.json()["detail"]["warnings"] == [
        "The authors asked that this reviewer not be invited."
    ]
    assert world.arn.confirmed == {}
    assert (await confirm(world, confirm=True)).status_code == 200


async def test_who_may_confirm(world, db_session):
    world.current = world.other_editor
    assert (await confirm(world)).status_code == 404
    world.current = world.manager
    assert (await confirm(world)).status_code == 403
    world.current = world.eic
    response = await confirm(world)
    assert response.status_code == 200
    # The EIC sees the pay link straight away
    assert response.json()["pay_url"].endswith(f"/publisher/pay/{world.job_id}")


# ----- Funding -----


async def test_funding_invites_the_reviewer_through_peer_review(world, db_session):
    await confirm(world)
    assert (await deliver(world, "job.funded", funded_data(world)))["handled"] is True
    job = await job_row(db_session, world)
    assert (job.status, job.pay_url) == ("FUNDED", None)
    [a] = await assignments(db_session)
    assert (a.invited_email, a.invited_name, a.status) == (
        REVIEWER_EMAIL,
        "Ana Reviewer",
        "INVITED",
    )
    assert (a.pool_job_id, a.invited_by) == (job.id, world.editor.id)
    note = (
        await db_session.execute(
            select(Notification).where(Notification.type == "peer_review.invitation")
        )
    ).scalar_one()
    assert note.recipient_email == REVIEWER_EMAIL
    assert "peer_review.assignment.invited" in await event_types(db_session)


async def test_funding_twice_invites_once(world, db_session):
    await confirm(world)
    await deliver(world, "job.funded", funded_data(world), event_id="evt_x")
    assert (await deliver(world, "job.funded", funded_data(world), event_id="evt_x"))[
        "handled"
    ] is False
    # A second, different event for the same funding: refused by peer-review
    await deliver(world, "job.funded", funded_data(world), event_id="evt_y")
    assert len(await assignments(db_session)) == 1
    failed = await db_session.scalars(
        select(DomainEvent.payload).where(
            DomainEvent.type == "pool_connector.invitation.failed"
        )
    )
    assert [p["reason"] for p in failed] == ["already-invited"]


async def test_funded_into_a_closed_round_invites_nobody(world, db_session):
    await confirm(world)
    closed = await world.client.post(
        f"/manuscripts/{world.m.id}/rounds/1/close", json={"reason": "Enough."}
    )
    assert closed.status_code == 200, closed.text
    await deliver(world, "job.funded", funded_data(world))
    assert await assignments(db_session) == []
    assert (await job_row(db_session, world)).status == "FUNDED"
    failed = (
        await db_session.execute(
            select(DomainEvent.payload).where(
                DomainEvent.type == "pool_connector.invitation.failed"
            )
        )
    ).scalar_one()
    assert failed == {"pool_job_id": world.job_id, "reason": "round-closed"}


async def test_an_authors_address_is_never_invited(world, db_session):
    await confirm(world)
    await deliver(world, "job.funded", funded_data(world, email="author@example.org"))
    assert await assignments(db_session) == []


async def test_expiry_invites_nobody(world, db_session):
    await confirm(world)
    await deliver(world, "job.expired", {"round": 1})
    assert (await job_row(db_session, world)).status == "EXPIRED"
    assert await assignments(db_session) == []
    notes = await db_session.scalars(select(Notification.recipient_email))
    assert REVIEWER_EMAIL not in notes.all()


async def test_an_add_on_round_is_left_for_pc8(world, db_session):
    await confirm(world)
    await deliver(world, "job.funded", {**funded_data(world), "round": 3})
    assert await assignments(db_session) == []


async def test_the_flag_off_hides_confirm(world, db_session, monkeypatch):
    monkeypatch.setattr(settings, "feature_reviewer_pool", False)
    assert (await confirm(world)).status_code == 404


async def test_funding_without_an_email_invites_nobody(world, db_session):
    await confirm(world)
    await deliver(world, "job.funded", funded_data(world, email=""))
    assert await assignments(db_session) == []
    failed = (
        await db_session.execute(
            select(DomainEvent.payload).where(
                DomainEvent.type == "pool_connector.invitation.failed"
            )
        )
    ).scalar_one()
    assert failed["reason"] == "no-email"
