"""
Event type registry and emit() (SPEC-events R2, R3; criteria 1 and 3).

The registry tests need no database; the commit/rollback tests use
acnetwork_test, through an async and a sync session.
"""

import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.events import (
    BOOL,
    FIELD_NAMES,
    INT,
    TIMESTAMP,
    UUID,
    Actor,
    EventPayloadError,
    UnknownEventTypeError,
    emit,
    enum_of,
    register_event_type,
)
from app.events import registry as registry_module
from app.models import ActorType, Base, DomainEvent, EventOutbox

TYPE = "test_module.widget.changed"


@pytest.fixture(autouse=True)
def isolated_registry(monkeypatch):
    """Types registered by a test vanish afterwards."""
    monkeypatch.setattr(registry_module, "_REGISTRY", dict(registry_module._REGISTRY))


@pytest.fixture
def widget_type():
    return register_event_type(
        TYPE,
        {
            "widget_id": UUID,
            "role": enum_of("EDITOR", "MANAGER"),
            "count": INT,
            "active": BOOL,
            "due_at": TIMESTAMP,
            "fields": FIELD_NAMES,
        },
    )


def _payload(**overrides):
    values = {
        "widget_id": uuid.uuid4(),
        "role": "EDITOR",
        "count": 3,
        "active": True,
        "due_at": datetime(2026, 11, 11, 9, 30, tzinfo=UTC),
        "fields": ["title", "issn_print"],
    }
    values.update(overrides)
    return values


class _FakeSession:
    def __init__(self):
        self.added = []

    def add(self, obj):
        self.added.append(obj)


# ── Registry ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "name",
    [
        "widget.changed",  # two parts
        "a.b.c.d",  # four parts
        "Test.widget.changed",  # uppercase
        "test-module.widget.changed",  # hyphen
        "test_module.widget.",  # empty part
        "1test.widget.changed",  # starts with a digit
        "test module.widget.changed",
    ],
)
def test_register_rejects_bad_names(name):
    with pytest.raises(ValueError, match="<module>.<entity>.<verb>"):
        register_event_type(name, {})


def test_register_rejects_a_duplicate(widget_type):
    with pytest.raises(ValueError, match="already registered"):
        register_event_type(TYPE, {})


def test_assignment_key_must_be_a_listed_uuid_key():
    with pytest.raises(ValueError, match="assignment_key"):
        register_event_type("test_module.a.happened", {"x": UUID}, assignment_key="y")
    with pytest.raises(ValueError, match="assignment_key"):
        register_event_type("test_module.b.happened", {"x": INT}, assignment_key="x")
    t = register_event_type(
        "test_module.c.happened", {"x": UUID}, author_visible=True, assignment_key="x"
    )
    assert (t.author_visible, t.assignment_key) == (True, "x")


def test_registered_type_is_frozen(widget_type):
    with pytest.raises(AttributeError):
        widget_type.author_visible = True


# ── emit() validation (criterion 3) ────────────────────────────────────────


def test_emit_adds_the_row_to_the_session(widget_type):
    db = _FakeSession()
    journal_id, user_id = uuid.uuid4(), uuid.uuid4()
    payload = _payload()
    ev = emit(
        db, TYPE, journal_id=journal_id, actor=Actor.user(user_id), payload=payload
    )
    assert db.added == [ev]
    assert (ev.type, ev.journal_id, ev.manuscript_id) == (TYPE, journal_id, None)
    assert (ev.actor_type, ev.actor_id) == (ActorType.USER, user_id)
    # Stored as JSON: ids and timestamps as strings
    assert ev.payload == {
        "widget_id": str(payload["widget_id"]),
        "role": "EDITOR",
        "count": 3,
        "active": True,
        "due_at": "2026-11-11T09:30:00+00:00",
        "fields": ["title", "issn_print"],
    }


def test_emit_raises_on_an_unregistered_type():
    with pytest.raises(UnknownEventTypeError):
        emit(_FakeSession(), "test_module.nothing.happened", actor=Actor.system())


def test_emit_raises_on_an_unlisted_key(widget_type):
    with pytest.raises(EventPayloadError, match="email"):
        emit(
            _FakeSession(),
            TYPE,
            actor=Actor.system(),
            payload=_payload(email="a@b.org"),
        )


def test_emit_raises_on_a_missing_key(widget_type):
    payload = _payload()
    del payload["count"]
    with pytest.raises(EventPayloadError, match="count"):
        emit(_FakeSession(), TYPE, actor=Actor.system(), payload=payload)


@pytest.mark.parametrize(
    "key,value",
    [
        ("widget_id", "3f2b8c1e-0000-0000-0000-000000000000"),  # string, not an id
        ("widget_id", None),
        ("role", "OWNER"),
        ("count", "3"),
        ("count", True),  # bool is not an int here
        ("count", 2.5),
        ("active", 1),
        ("due_at", "2026-11-11"),
        ("due_at", datetime(2026, 11, 11)),  # naive
        ("fields", "title"),
        ("fields", ["Title has spaces"]),
        ("fields", [1]),
    ],
)
def test_emit_raises_on_a_value_of_the_wrong_kind(widget_type, key, value):
    with pytest.raises(EventPayloadError, match=key):
        emit(
            _FakeSession(), TYPE, actor=Actor.system(), payload=_payload(**{key: value})
        )


def test_emit_raises_on_ids_that_are_not_uuids(widget_type):
    with pytest.raises(EventPayloadError, match="journal_id"):
        emit(
            _FakeSession(),
            TYPE,
            journal_id="j1",
            actor=Actor.system(),
            payload=_payload(),
        )
    with pytest.raises(EventPayloadError, match="manuscript_id"):
        emit(
            _FakeSession(),
            TYPE,
            manuscript_id=7,
            actor=Actor.system(),
            payload=_payload(),
        )


def test_enum_members_are_stored_by_value(widget_type):
    from app.models import RoleEnum

    t = register_event_type("test_module.member.added", {"role": enum_of(*RoleEnum)})
    ev = emit(
        _FakeSession(),
        t.name,
        actor=Actor.system(),
        payload={"role": RoleEnum.JOURNAL_MANAGER},
    )
    assert ev.payload == {"role": "JOURNAL_MANAGER"}


def test_actor_constructors():
    uid = uuid.uuid4()
    assert (Actor.user(uid).type, Actor.user(uid).id) == (ActorType.USER, uid)
    assert (Actor.agent(uid).type, Actor.agent(uid).id) == (ActorType.AGENT, uid)
    assert (Actor.system().type, Actor.system().id) == (ActorType.SYSTEM, None)
    with pytest.raises(TypeError):
        Actor.user(str(uid))


# ── Commit and rollback (criterion 1, event half) ───────────────────────────


async def _count(db):
    return (
        await db.execute(select(func.count()).select_from(DomainEvent))
    ).scalar_one()


async def test_async_commit_writes_one_event(widget_type, db_session):
    ev = emit(db_session, TYPE, actor=Actor.system(), payload=_payload())
    await db_session.commit()
    assert await _count(db_session) == 1
    row = (await db_session.execute(select(DomainEvent))).scalar_one()
    assert row.id == ev.id and row.seq is not None
    assert row.payload["role"] == "EDITOR"


async def test_async_rollback_writes_nothing(widget_type, db_session):
    emit(db_session, TYPE, actor=Actor.system(), payload=_payload())
    await db_session.flush()
    await db_session.rollback()
    assert await _count(db_session) == 0


@pytest.fixture
def sync_db(create_test_db):
    engine = create_engine(os.environ["DATABASE_URL_SYNC"])
    tables = [DomainEvent.__table__, EventOutbox.__table__]
    Base.metadata.drop_all(engine, tables=tables)
    Base.metadata.create_all(engine, tables=tables)
    with Session(engine) as session:
        yield session
    Base.metadata.drop_all(engine, tables=tables)
    engine.dispose()


def test_sync_commit_and_rollback(widget_type, sync_db):
    def count():
        return sync_db.execute(
            select(func.count()).select_from(DomainEvent)
        ).scalar_one()

    emit(sync_db, TYPE, actor=Actor.system(), payload=_payload())
    sync_db.flush()
    sync_db.rollback()
    assert count() == 0

    emit(sync_db, TYPE, actor=Actor.user(uuid.uuid4()), payload=_payload())
    sync_db.commit()
    assert count() == 1
