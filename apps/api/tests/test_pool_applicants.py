"""
Applicants, search and invitations (SPEC-pool-connector R3; task PC5),
against the fake ARN: they pass through with the journal's key, applicants
are screened (an author is blocked, criterion 3; an excluded reviewer warns),
and `application.received` tells the round. Real database (create_all).
"""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models import DomainEvent
from app.models.contributor import Contributor
from app.models.pool import PoolJob
from app.models.reviewer_suggestion import ReviewerSuggestion
from app.pool_connector import webhooks
from app.workers import file_tasks

from .fake_arn import card, signed, wired
from .pool_world import build, client_for, open_round

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
AUTHOR_ORCID = "0000-0002-1825-0097"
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
            yield w


def job_url(w, suffix="") -> str:
    return f"/manuscripts/{w.m.id}/rounds/1/pool-jobs/{w.job_id}{suffix}"


async def test_applicants_pass_through_with_the_journals_key(world, db_session):
    ana = card("Ana Reviewer", "0000-0001-0000-0001")
    world.arn.applicants[world.job_id] = [ana]
    response = await world.client.get(job_url(world, "/applicants"))
    assert response.status_code == 200
    assert response.json() == {"applicants": [{**ana, "blocked": None, "warnings": []}]}
    request = world.arn.requests[-1]
    assert request.url.path == f"/api/v1/jobs/{world.job_id}/applicants"
    assert request.headers["authorization"] == f"Bearer {world.arn_journal.key}"


async def test_an_author_is_blocked(world, db_session):
    """Criterion 3: an applicant whose ORCID iD is a contributor's."""
    world.arn.applicants[world.job_id] = [card("Ada Author", AUTHOR_ORCID.lower())]
    [found] = (await world.client.get(job_url(world, "/applicants"))).json()[
        "applicants"
    ]
    assert found["blocked"] == "An author of this manuscript can't review it."


async def test_any_authors_orcid_counts(world, db_session):
    """A second contributor's, and one only on the linked account."""
    db_session.add(
        Contributor(
            manuscript_id=world.m.id,
            position=2,
            display_name="Co Author",
            email="co@example.org",
            orcid_id="0000-0003-0000-0003",
        )
    )
    world.author.orcid_id = "0000-0004-0000-0004"
    await db_session.commit()
    world.arn.applicants[world.job_id] = [
        card("Co", "0000-0003-0000-0003"),
        card("Linked", "0000-0004-0000-0004"),
        card("Stranger", "0000-0005-0000-0005"),
    ]
    found = (await world.client.get(job_url(world, "/applicants"))).json()["applicants"]
    assert [bool(a["blocked"]) for a in found] == [True, True, False]


async def test_an_excluded_reviewer_warns(world, db_session):
    db_session.add(
        ReviewerSuggestion(
            manuscript_id=world.m.id, kind="EXCLUDED", name="Rival Reviewer"
        )
    )
    await db_session.commit()
    world.arn.applicants[world.job_id] = [card("rival reviewer", "0000-0006-0000-0006")]
    [found] = (await world.client.get(job_url(world, "/applicants"))).json()[
        "applicants"
    ]
    assert found["blocked"] is None
    assert found["warnings"] == ["The authors asked that this reviewer not be invited."]


async def test_inviting_passes_through(world, db_session):
    reviewer_id = str(uuid.uuid4())
    response = await world.client.post(
        job_url(world, "/invite"), json={"reviewer_id": reviewer_id}
    )
    assert response.status_code == 202
    assert world.arn.invited == [(world.job_id, reviewer_id)]
    again = await world.client.post(
        job_url(world, "/invite"), json={"reviewer_id": reviewer_id}
    )
    assert again.status_code == 409
    assert again.json()["detail"]["type"].endswith("/arn-already_invited")


async def test_only_an_open_job_takes_invitations(world, db_session):
    job = await db_session.get(PoolJob, uuid.UUID(world.job_id))
    job.status = "AWAITING_FUNDING"
    await db_session.commit()
    response = await world.client.post(
        job_url(world, "/invite"), json={"reviewer_id": str(uuid.uuid4())}
    )
    assert response.status_code == 409
    assert world.arn.invited == []


async def test_who_may_see_and_invite(world, db_session):
    for who, code in ((world.other_editor, 404), (world.manager, 403)):
        world.current = who
        assert (
            await world.client.get(job_url(world, "/applicants"))
        ).status_code == code
        response = await world.client.post(
            job_url(world, "/invite"), json={"reviewer_id": str(uuid.uuid4())}
        )
        assert response.status_code == code
    world.current = world.eic
    assert (await world.client.get(job_url(world, "/applicants"))).status_code == 200


async def test_a_job_of_another_round_or_journal_is_not_found(world, db_session):
    wrong = f"/manuscripts/{world.m.id}/rounds/1/pool-jobs/{uuid.uuid4()}/applicants"
    assert (await world.client.get(wrong)).status_code == 404
    second_round = (
        f"/manuscripts/{world.m.id}/rounds/2/pool-jobs/{world.job_id}/applicants"
    )
    assert (await world.client.get(second_round)).status_code == 404


async def test_search_passes_through(world, db_session):
    world.arn.reviewers = [
        card("Ana", "0000-0001-0000-0001", ["Assessment"]),
        card("Ben", "0000-0001-0000-0002", ["Ecology"]),
    ]
    response = await world.client.get(
        f"/journals/{world.journal.id}/pool/search",
        params={"topic": "assess", "field": "social_sciences", "limit": 5},
    )
    assert response.status_code == 200
    assert [r["name"] for r in response.json()["reviewers"]] == ["Ana"]
    request = world.arn.requests[-1]
    assert request.url.path == "/api/v1/reviewers/search"
    assert dict(request.url.params) == {
        "topic": "assess",
        "limit": "5",
        "field": "social_sciences",
    }
    assert request.headers["authorization"] == f"Bearer {world.arn_journal.key}"


async def test_search_is_for_the_journals_editors(world, db_session):
    url = f"/journals/{world.journal.id}/pool/search?topic=assessment"
    world.current = world.manager
    assert (await world.client.get(url)).status_code == 403
    world.current = world.other_editor
    assert (await world.client.get(url)).status_code == 200
    bad = f"/journals/{world.journal.id}/pool/search?topic=a"
    assert (await world.client.get(bad)).status_code == 422


async def test_fields_pass_through_for_the_journals_editors(world, db_session):
    url = f"/journals/{world.journal.id}/pool/fields"
    response = await world.client.get(url)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["floor_cents"] == 2000
    assert {f["id"] for f in body["fields"]} == {"ecology", "economics"}
    # Ours: free jobs (from ARN's ping) and the journal's languages
    assert (body["free_jobs_allowed"], body["languages"]) == (False, ["en"])
    fields, ping = world.arn.requests[-2:]
    assert (fields.url.path, ping.url.path) == ("/api/v1/fields", "/api/v1/ping")
    assert fields.headers["authorization"] == f"Bearer {world.arn_journal.key}"
    world.current = world.manager
    assert (await world.client.get(url)).status_code == 403


async def test_an_application_tells_the_round(world, db_session):
    body = world.arn.event(
        world.arn_journal,
        "application.received",
        world.job_id,
        {"reviewer": card("Ana", "0000-0001-0000-0001"), "via": "invitation"},
    )
    raw, headers = signed(world.arn_journal.webhook_secret, body, int(NOW.timestamp()))
    response = await world.client.post(
        f"/pool/webhooks/{world.journal.id}", content=raw, headers=headers
    )
    assert response.json() == {"handled": True}
    event = (
        await db_session.execute(
            select(DomainEvent).where(
                DomainEvent.type == "pool_connector.application.received"
            )
        )
    ).scalar_one()
    # Ids and values only: no name or ORCID iD in Core's event
    assert event.payload == {"pool_job_id": world.job_id, "via": "invitation"}


async def test_a_disconnected_journal_cant_list(world, db_session):
    from app.pool_connector.connections import disconnect

    await disconnect(db_session, world.journal.id)
    await db_session.commit()
    response = await world.client.get(job_url(world, "/applicants"))
    assert response.status_code == 409


async def test_the_flag_off_hides_them(world, db_session, monkeypatch):
    monkeypatch.setattr(settings, "feature_reviewer_pool", False)
    assert (await world.client.get(job_url(world, "/applicants"))).status_code == 404
    url = f"/journals/{world.journal.id}/pool/search?topic=assessment"
    assert (await world.client.get(url)).status_code == 404
    url = f"/journals/{world.journal.id}/pool/fields"
    assert (await world.client.get(url)).status_code == 404
