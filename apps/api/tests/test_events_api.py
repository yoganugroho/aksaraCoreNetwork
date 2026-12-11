"""
Event log read API and outbox admin (SPEC-events R5, R6; task E5).
Real routers and database (create_all); only the current user is swapped and
Celery is faked.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.events import USER_ID, UUID, Actor, emit, register_event_type, register_handler
from app.events import handlers as handlers_module
from app.events import registry as registry_module
from app.main import create_app
from app.models import (
    DomainEvent,
    EventOutbox,
    Journal,
    JournalMembership,
    OutboxStatus,
    RoleEnum,
    User,
)
from app.workers import event_tasks

R = RoleEnum
WIDGET = "test_module.widget.changed"
A_B = "test_module.a_b.changed"
AXB = "test_module.axb.changed"


@pytest.fixture(autouse=True)
def types(monkeypatch):
    monkeypatch.setattr(registry_module, "_REGISTRY", dict(registry_module._REGISTRY))
    monkeypatch.setattr(handlers_module, "_HANDLERS", dict(handlers_module._HANDLERS))
    for name in (WIDGET, A_B, AXB):
        register_event_type(name, {"widget_id": UUID})


@pytest.fixture
def queued(monkeypatch):
    calls = []
    monkeypatch.setattr(
        event_tasks.deliver_event,
        "apply_async",
        lambda args=None, **kw: calls.append(args),
    )
    return calls


class World:
    def __init__(self, db):
        self.db = db
        self.current: User | None = None

    async def setup(self):
        self.journal = Journal(name="Here")
        self.other = Journal(name="Elsewhere")
        self.db.add_all([self.journal, self.other])
        await self.db.commit()

    async def user(self, email, *roles, journal=None, platform=False):
        user = User(
            email=email, hashed_password="x", full_name=email.split("@")[0].title()
        )
        self.db.add(user)
        await self.db.flush()
        if platform:
            self.db.add(
                JournalMembership(user_id=user.id, journal_id=None, role=R.SUPER_ADMIN)
            )
        for role in roles:
            self.db.add(
                JournalMembership(
                    user_id=user.id, journal_id=(journal or self.journal).id, role=role
                )
            )
        await self.db.commit()
        return user

    async def event(
        self,
        type=WIDGET,
        journal="here",
        actor=None,
        manuscript_id=None,
        occurred_at=None,
    ):
        journal_id = {"here": self.journal.id, "other": self.other.id, None: None}[
            journal
        ]
        ev = emit(
            self.db,
            type,
            journal_id=journal_id,
            manuscript_id=manuscript_id,
            actor=actor or Actor.system(),
            payload={"widget_id": uuid.uuid4()},
        )
        if occurred_at:
            ev.occurred_at = occurred_at
        await self.db.commit()
        return ev.id


@pytest.fixture
async def world(db_session):
    w = World(db_session)
    await w.setup()
    return w


@pytest.fixture
async def client(world, db_session):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: world.current
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


def url(world, journal=None):
    return f"/journals/{(journal or world.journal).id}/events"


async def as_manager(world):
    world.current = await world.user("manager@example.org", R.JOURNAL_MANAGER)
    return world.current


# ── GET /journals/{id}/events: who may read ───────────────────────────────


@pytest.mark.parametrize(
    ("roles", "platform", "status"),
    [
        ((), True, 200),
        ((R.JOURNAL_MANAGER,), False, 200),
        ((R.EDITOR_IN_CHIEF,), False, 200),
        ((R.ASSOCIATE_EDITOR,), False, 403),
        ((R.REVIEWER, R.AUTHOR), False, 403),
        ((), False, 403),
    ],
)
async def test_who_can_read_the_journal_log(world, client, roles, platform, status):
    world.current = await world.user("caller@example.org", *roles, platform=platform)
    assert (await client.get(url(world))).status_code == status


async def test_manager_of_another_journal_gets_403(world, client):
    world.current = await world.user(
        "m@example.org", R.JOURNAL_MANAGER, journal=world.other
    )
    assert (await client.get(url(world))).status_code == 403


async def test_unknown_journal_is_404(world, client):
    await as_manager(world)
    assert (await client.get(f"/journals/{uuid.uuid4()}/events")).status_code == 404


# ── Contents, order, pagination, filters ─────────────────────────────────


async def test_lists_only_this_journals_events_newest_first(world, client):
    await as_manager(world)
    first = await world.event()
    await world.event(journal="other")
    await world.event(journal=None)  # platform event
    second = await world.event()

    body = (await client.get(url(world))).json()
    assert [e["id"] for e in body["items"]] == [str(second), str(first)]
    assert body["next_cursor"] is None


async def test_cursor_pagination(world, client):
    await as_manager(world)
    ids = [str(await world.event()) for _ in range(5)]

    seen, cursor = [], None
    pages = 0
    while True:
        params = {"limit": 2} | ({"before": cursor} if cursor else {})
        body = (await client.get(url(world), params=params)).json()
        seen += [e["id"] for e in body["items"]]
        pages += 1
        cursor = body["next_cursor"]
        if cursor is None:
            break
    assert seen == ids[::-1]
    assert pages == 3


async def test_type_prefix_filter_treats_underscore_literally(world, client):
    await as_manager(world)
    a_b = await world.event(type=A_B)
    await world.event(type=AXB)
    await world.event(type=WIDGET)

    body = (await client.get(url(world), params={"type": "test_module.a_b"})).json()
    assert [e["id"] for e in body["items"]] == [str(a_b)]
    body = (await client.get(url(world), params={"type": "test_module."})).json()
    assert len(body["items"]) == 3


async def test_manuscript_actor_and_time_filters(world, client):
    me = await as_manager(world)
    ms = uuid.uuid4()
    t0 = datetime(2026, 11, 1, tzinfo=UTC)
    on_ms = await world.event(manuscript_id=ms, occurred_at=t0)
    by_me = await world.event(
        actor=Actor.user(me.id), occurred_at=t0 + timedelta(days=2)
    )
    later = await world.event(occurred_at=t0 + timedelta(days=5))

    async def ids(**params):
        body = (await client.get(url(world), params=params)).json()
        return {e["id"] for e in body["items"]}

    assert await ids(manuscript_id=str(ms)) == {str(on_ms)}
    assert await ids(actor_id=str(me.id)) == {str(by_me)}
    window = {
        "from": (t0 + timedelta(days=1)).isoformat(),
        "to": (t0 + timedelta(days=3)).isoformat(),
    }
    assert await ids(**window) == {str(by_me)}
    assert await ids(**{"from": (t0 + timedelta(days=4)).isoformat()}) == {str(later)}


async def test_actor_names_are_resolved_at_read_time(world, client, db_session):
    me = await as_manager(world)
    mine = await world.event(actor=Actor.user(me.id))
    await world.event()  # system

    items = (await client.get(url(world))).json()["items"]
    system, user = items
    assert user["id"] == str(mine)
    assert user["actor"] == {"type": "USER", "id": str(me.id), "name": "Manager"}
    assert system["actor"] == {"type": "SYSTEM", "id": None, "name": None}
    assert set(user) == {
        "id",
        "seq",
        "type",
        "occurred_at",
        "journal_id",
        "manuscript_id",
        "actor",
        "payload",
        "payload_names",
    }

    # A rename shows up on the next read; the stored event still has ids only.
    me.full_name = "Renamed"
    await db_session.commit()
    items = (await client.get(url(world))).json()["items"]
    assert items[1]["actor"]["name"] == "Renamed"
    row = (
        await db_session.execute(select(DomainEvent).where(DomainEvent.id == mine))
    ).scalar_one()
    assert "Manager" not in str(row.payload) and "Renamed" not in str(row.payload)


# ── GET /admin/events ─────────────────────────────────────────────────────


async def test_admin_events_is_super_admin_only_and_includes_platform_events(
    world, client
):
    here = await world.event()
    other = await world.event(journal="other")
    platform = await world.event(journal=None)

    world.current = await world.user("m@example.org", R.JOURNAL_MANAGER)
    assert (await client.get("/admin/events")).status_code == 403

    world.current = await world.user("admin@example.org", platform=True)
    body = (await client.get("/admin/events")).json()
    assert [e["id"] for e in body["items"]] == [str(platform), str(other), str(here)]
    body = (
        await client.get("/admin/events", params={"journal_id": str(world.other.id)})
    ).json()
    assert [e["id"] for e in body["items"]] == [str(other)]


# ── Outbox admin ──────────────────────────────────────────────────────────


async def _outbox_rows(world, queued):
    register_handler("test_module.h1", [WIDGET], lambda db, ev: None)
    register_handler("test_module.h2", [WIDGET], lambda db, ev: None)
    event_id = await world.event()
    rows = (
        (await world.db.execute(select(EventOutbox).order_by(EventOutbox.handler)))
        .scalars()
        .all()
    )
    failed, delivered = rows
    failed.status, failed.attempts, failed.last_error = (
        OutboxStatus.FAILED,
        5,
        "Boom: x",
    )
    delivered.status = OutboxStatus.DELIVERED
    await world.db.commit()
    queued.clear()
    return event_id, failed.id, delivered.id


async def test_outbox_admin_is_super_admin_only(world, client, queued):
    _, failed, _ = await _outbox_rows(world, queued)
    world.current = await world.user("m@example.org", R.JOURNAL_MANAGER)
    assert (await client.get("/admin/events/outbox")).status_code == 403
    assert (
        await client.post(f"/admin/events/outbox/{failed}/retry")
    ).status_code == 403


async def test_outbox_lists_failed_rows(world, client, queued):
    event_id, failed, delivered = await _outbox_rows(world, queued)
    world.current = await world.user("admin@example.org", platform=True)

    rows = (
        await client.get("/admin/events/outbox", params={"status": "FAILED"})
    ).json()
    assert [(r["id"], r["event_id"], r["event_type"], r["handler"]) for r in rows] == [
        (str(failed), str(event_id), WIDGET, "test_module.h1")
    ]
    assert (rows[0]["attempts"], rows[0]["last_error"]) == (5, "Boom: x")
    rows = (
        await client.get("/admin/events/outbox", params={"status": "DELIVERED"})
    ).json()
    assert [r["id"] for r in rows] == [str(delivered)]


async def test_retry_requeues_a_failed_row(world, client, queued, db_session):
    _, failed, delivered = await _outbox_rows(world, queued)
    world.current = await world.user("admin@example.org", platform=True)

    resp = await client.post(f"/admin/events/outbox/{failed}/retry")
    assert resp.status_code == 200
    assert (resp.json()["status"], resp.json()["attempts"]) == ("PENDING", 0)
    assert queued == [[str(failed)]]
    row = (
        await db_session.execute(
            select(EventOutbox)
            .where(EventOutbox.id == failed)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert (row.status, row.attempts) == (OutboxStatus.PENDING, 0)

    assert (
        await client.post(f"/admin/events/outbox/{delivered}/retry")
    ).status_code == 409
    assert (
        await client.post(f"/admin/events/outbox/{uuid.uuid4()}/retry")
    ).status_code == 404
    assert queued == [[str(failed)]]


async def test_payload_user_ids_get_names_for_staff(world, client, db_session):
    me = await as_manager(world)
    bob = await world.user("bob@example.org")
    register_event_type("test_module.person.added", {"user_id": USER_ID, "other": UUID})
    emit(
        db_session,
        "test_module.person.added",
        journal_id=world.journal.id,
        actor=Actor.user(me.id),
        payload={"user_id": bob.id, "other": bob.id},
    )
    await db_session.commit()

    [item] = (await client.get(url(world))).json()["items"]
    # Only USER_ID keys are named; a plain UUID key holding the same id isn't.
    assert item["payload_names"] == {"user_id": "Bob"}
    assert item["payload"] == {"user_id": str(bob.id), "other": str(bob.id)}
