"""
The production view, notifications, reminders, timeline and queue
(SPEC-production R5; task T5; criteria 5 and 6). Real database (create_all);
storage is faked. Builds on the copyedit tests' world.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.main import create_app
from app.models import CopyeditRound, Notification, Proof
from app.notifications.types import REGISTRY, NotificationType
from app.production.reminders import send_reminders

from . import test_production_copyedit as _copyedit
from .test_production_galley import _galley, _request, stored  # noqa: F401

world, client = _copyedit.world, _copyedit.client
_url, _send, _pdf = _copyedit._url, _copyedit._send, _copyedit._pdf

NOW = datetime.now(UTC)
N = NotificationType


async def _view(client, world):
    return await client.get(f"/manuscripts/{world.m.id}/production")


async def _notices(db, type_):
    found = await db.execute(select(Notification).where(Notification.type == type_))
    return {n.user_id for n in found.scalars()}


# ── The view (R5) ─────────────────────────────────────────────────────────


async def test_staff_and_author_views(world, client, db_session):
    await client.post(_url(world, "skip-copyedit"), json={"note": "Formatted already"})
    staff = (await _view(client, world)).json()
    assert staff["editorial_state"] == "IN_PRODUCTION"
    assert staff["skip"]["note"] == "Formatted already"
    assert staff["actions"] == ["upload_galley"]
    assert (staff["turn"], staff["since"] is not None) == ("editor", True)

    for who in ("author", "coauthor", "corresponding"):
        world.current = getattr(world, who)
        r = await _view(client, world)
        assert r.status_code == 200, who
        author = r.json()
        assert author["skip"]["note"] is None  # staff-only (R5)
        assert author["actions"] == []
        assert author["turn"] == "editor"


@pytest.mark.parametrize(
    ("who", "status"),
    [("outsider", 404), ("unassigned", 404), ("manager", 200), ("eic", 200)],
)
async def test_who_sees_the_view(world, client, who, status):
    world.current = getattr(world, who)
    r = await _view(client, world)
    assert r.status_code == status
    if who == "manager":
        assert r.json()["actions"] == []  # reads, doesn't run production


async def test_a_reviewer_gets_404(world, client, db_session):
    """Criterion 5 for the view: a reviewer of a round is not staff or author."""
    from app.models.review_assignment import ReviewAssignment
    from app.models.review_round import ReviewRound

    rnd = ReviewRound(
        manuscript_id=world.m.id,
        version_id=world.v2.id,
        number=1,
        blind_mode="DOUBLE_BLIND",
        started_at=NOW,
    )
    db_session.add(rnd)
    await db_session.flush()
    db_session.add(
        ReviewAssignment(
            round_id=rnd.id,
            invited_email=world.outsider.email,
            invited_name="Reviewer",
            user_id=world.outsider.id,
            status="SUBMITTED",
            invited_at=NOW,
        )
    )
    await db_session.commit()
    world.current = world.outsider
    assert (await _view(client, world)).status_code == 404


async def test_actions_and_turns_follow_the_work(world, client, db_session):
    assert (await _view(client, world)).json()["actions"] == [
        "send_copyedit",
        "skip_copyedit",
    ]
    await _send(client, world)
    view = (await _view(client, world)).json()
    assert (view["actions"], view["turn"]) == ([], "author")
    assert [r["number"] for r in view["rounds"]] == [1]

    world.current = world.corresponding
    view = (await _view(client, world)).json()
    assert view["actions"] == ["approve_copyedit", "request_changes"]
    await client.post(_url(world, "copyedit-rounds/1/approve"))

    world.current = world.handler
    assert (await _view(client, world)).json()["actions"] == ["upload_galley"]
    galley = (await _galley(client, world)).json()["file_id"]
    view = (await _view(client, world)).json()
    assert view["actions"] == ["request_proof", "upload_galley"]
    assert [(g["file_id"], g["current"]) for g in view["galleys"]] == [(galley, True)]

    proof = (await _request(client, world)).json()
    view = (await _view(client, world)).json()
    assert (view["actions"], view["turn"]) == ([], "author")

    await db_session.execute(
        update(Proof).values(requested_at=NOW - timedelta(days=15))
    )
    await db_session.commit()
    assert (await _view(client, world)).json()["actions"] == ["sign_off"]

    world.current = world.author
    assert (await _view(client, world)).json()["actions"] == [
        "approve_proof",
        "send_corrections",
    ]
    await client.post(_url(world, f"proofs/{proof['id']}/approve"))
    world.current = world.handler
    view = (await _view(client, world)).json()
    assert (view["actions"], view["turn"]) == (["sign_off"], "editor")
    await client.post(_url(world, f"proofs/{proof['id']}/sign-off"))
    view = (await _view(client, world)).json()
    assert view["turn"] == "publishing"
    assert view["galleys"][0]["signed_off"] is True
    assert view["actions"] == ["upload_galley"]


# ── Notifications (R5) ────────────────────────────────────────────────────


async def test_each_turn_tells_the_other_side(world, client, db_session):
    authors = {world.author.id, world.corresponding.id}
    await _send(client, world)
    assert await _notices(db_session, N.PRODUCTION_COPYEDIT_SENT) == authors

    world.current = world.author
    await client.post(
        _url(world, "copyedit-rounds/1/request-changes"), data={"note": "Fix"}
    )
    assert await _notices(db_session, N.PRODUCTION_COPYEDIT_ANSWERED) == {
        world.handler.id
    }

    world.current = world.handler
    await _send(client, world)
    world.current = world.corresponding
    await client.post(_url(world, "copyedit-rounds/2/approve"))
    world.current = world.handler
    await _galley(client, world)
    proof = (await _request(client, world)).json()
    assert await _notices(db_session, N.PRODUCTION_PROOF_REQUESTED) == authors
    world.current = world.author
    await client.post(_url(world, f"proofs/{proof['id']}/approve"))
    assert await _notices(db_session, N.PRODUCTION_PROOF_ANSWERED) == {world.handler.id}


async def test_the_eic_who_sent_it_is_told_too(world, client, db_session):
    world.current = world.eic
    await _send(client, world)
    world.current = world.author
    await client.post(_url(world, "copyedit-rounds/1/approve"))
    assert await _notices(db_session, N.PRODUCTION_COPYEDIT_ANSWERED) == {
        world.handler.id,
        world.eic.id,
    }


def test_no_production_notice_is_reviewer_facing():
    for t, spec in REGISTRY.items():
        if t.value.startswith("production."):
            assert not spec.reviewer_facing, t
            assert spec.sends_email, t


# ── Reminders (R5) ────────────────────────────────────────────────────────


async def test_one_reminder_per_open_request(world, client, db_session):
    await _send(client, world)
    assert vars(await send_reminders(db_session)) == {"copyedit": 0, "proof": 0}

    await db_session.execute(
        update(CopyeditRound).values(sent_at=NOW - timedelta(days=7, minutes=1))
    )
    await db_session.commit()
    assert vars(await send_reminders(db_session)) == {"copyedit": 1, "proof": 0}
    assert await _notices(db_session, N.PRODUCTION_AUTHOR_REMINDER) == {
        world.author.id,
        world.corresponding.id,
    }
    assert vars(await send_reminders(db_session)) == {"copyedit": 0, "proof": 0}

    world.current = world.author
    await client.post(_url(world, "copyedit-rounds/1/approve"))
    world.current = world.handler
    await _galley(client, world)
    await _request(client, world)
    await db_session.execute(update(Proof).values(requested_at=NOW - timedelta(days=8)))
    await db_session.commit()
    assert vars(await send_reminders(db_session)) == {"copyedit": 0, "proof": 1}
    assert vars(await send_reminders(db_session)) == {"copyedit": 0, "proof": 0}


def test_reminders_run_daily():
    from app.workers.celery_app import celery_app

    entry = celery_app.conf.beat_schedule["production-reminders"]
    assert entry["task"] == "app.workers.production_tasks.send_reminders"


# ── Timeline (R5) ─────────────────────────────────────────────────────────


async def test_production_events_are_in_the_author_timeline(world, client):
    await _send(client, world)
    world.current = world.author
    r = await client.get(f"/manuscripts/{world.m.id}/timeline")
    assert r.status_code == 200
    types = [i.get("type") or i.get("event_type") for i in r.json()["items"]]
    assert "production.copyedit.sent" in types, r.json()


# ── Queue (R5) ────────────────────────────────────────────────────────────


async def test_the_production_queue(world, client, db_session):
    url = f"/journals/{world.journal.id}/production-queue"
    world.current = world.eic
    [row] = (await client.get(url)).json()["items"]
    assert (row["id"], row["turn"], row["editorial_state"]) == (
        str(world.m.id),
        "editor",
        "ACCEPTED",
    )
    world.current = world.handler
    await _send(client, world)
    world.current = world.manager
    [row] = (await client.get(url)).json()["items"]
    assert (row["turn"], row["editorial_state"]) == ("author", "IN_COPYEDIT")
    # Associate editors see only their papers; authors aren't staff
    world.current = world.unassigned
    assert (await client.get(url)).json()["items"] == []
    world.current = world.handler
    assert len((await client.get(url)).json()["items"]) == 1
    world.current = world.author
    assert (await client.get(url)).status_code == 403


# ── Anonymity registry ────────────────────────────────────────────────────


def test_no_production_route_is_a_reviewer_route():
    paths = create_app().openapi()["paths"]
    tagged = [
        (path, method)
        for path, ops in paths.items()
        if "/production" in path
        for method, op in ops.items()
        if "reviewer" in op.get("tags", [])
    ]
    assert tagged == []
    assert any(p.endswith("/production") for p in paths)
