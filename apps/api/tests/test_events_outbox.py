"""
Handlers and outbox delivery (SPEC-events R5; criteria 1 and 4).
DB-backed (`make infra`); Celery is patched, nothing is queued for real.
Tasks run in-process the way the notification task tests run them.
"""

import uuid

import pytest
from celery.exceptions import Retry
from sqlalchemy import select

from app.events import UUID, Actor, emit, register_event_type, register_handler
from app.events import handlers as handlers_module
from app.events import registry as registry_module
from app.models import DomainEvent, EventOutbox, OutboxStatus
from app.workers import event_tasks

TYPE = "test_module.widget.changed"
OTHER = "test_module.widget.removed"


@pytest.fixture(autouse=True)
def isolated_registries(monkeypatch):
    monkeypatch.setattr(registry_module, "_REGISTRY", dict(registry_module._REGISTRY))
    monkeypatch.setattr(handlers_module, "_HANDLERS", dict(handlers_module._HANDLERS))
    register_event_type(TYPE, {"widget_id": UUID})
    register_event_type(OTHER, {"widget_id": UUID})


@pytest.fixture
def queued(monkeypatch):
    """Record apply_async calls instead of talking to Redis."""
    calls = []

    def fake_apply_async(args=None, kwargs=None, **options):
        calls.append(args)

    monkeypatch.setattr(event_tasks.deliver_event, "apply_async", fake_apply_async)
    return calls


@pytest.fixture
def retries(monkeypatch):
    """Record self.retry() calls instead of re-queueing."""
    calls = []

    def fake_retry(**kwargs):
        calls.append(kwargs)
        return Retry()

    monkeypatch.setattr(event_tasks.deliver_event, "retry", fake_retry)
    return calls


class Recorder:
    """A handler that records the events it saw and fails `fail_times` times."""

    def __init__(self, fail_times=0):
        self.seen = []
        self.fail_times = fail_times

    def __call__(self, db, event):
        self.seen.append(event.id)
        if self.fail_times:
            self.fail_times -= 1
            raise RuntimeError("handler broke")


def _emit(db):
    """Emit a TYPE event; returns its id (read before any expire_all())."""
    return emit(db, TYPE, actor=Actor.system(), payload={"widget_id": uuid.uuid4()}).id


def _run(outbox_id):
    """Run the task once; a retry request is swallowed (the test checks it)."""
    try:
        event_tasks.deliver_event.run(str(outbox_id))
    except Retry:
        pass


async def _outbox(db):
    db.expire_all()
    return (
        (await db.execute(select(EventOutbox).order_by(EventOutbox.handler)))
        .scalars()
        .all()
    )


# ── Registration ───────────────────────────────────────────────────────────


def test_register_handler_rejects_unknown_types_and_duplicates():
    with pytest.raises(LookupError):
        register_handler("test_module.h", ["test_module.nothing.happened"], Recorder())
    register_handler("test_module.h", [TYPE], Recorder())
    with pytest.raises(ValueError, match="already registered"):
        register_handler("test_module.h", [OTHER], Recorder())


# ── emit() writes outbox rows; commit queues, rollback doesn't ─────────────


async def test_emit_writes_one_outbox_row_per_handler(db_session, queued):
    register_handler("test_module.a", [TYPE], Recorder())
    register_handler("test_module.b", [TYPE, OTHER], Recorder())
    register_handler("test_module.c", [OTHER], Recorder())
    event_id = _emit(db_session)
    await db_session.commit()

    rows = await _outbox(db_session)
    assert [(r.handler, r.event_id, r.status, r.attempts) for r in rows] == [
        ("test_module.a", event_id, OutboxStatus.PENDING, 0),
        ("test_module.b", event_id, OutboxStatus.PENDING, 0),
    ]
    assert sorted(queued) == sorted([[str(r.id)] for r in rows])


async def test_event_without_handlers_has_no_outbox_rows(db_session, queued):
    _emit(db_session)
    await db_session.commit()
    assert await _outbox(db_session) == []
    assert queued == []


async def test_rollback_queues_nothing_and_writes_nothing(db_session, queued):
    register_handler("test_module.a", [TYPE], Recorder())
    _emit(db_session)
    await db_session.flush()
    await db_session.rollback()
    assert queued == []
    assert await _outbox(db_session) == []
    assert (await db_session.execute(select(DomainEvent))).first() is None

    # A later commit on the same session doesn't send the dropped rows.
    _emit(db_session)
    await db_session.commit()
    assert len(queued) == 1


# ── Delivery (criteria 1 and 4) ────────────────────────────────────────────


async def test_task_runs_the_handler_and_marks_delivered(db_session, queued):
    handler = Recorder()
    register_handler("test_module.a", [TYPE], handler)
    event_id = _emit(db_session)
    await db_session.commit()
    (outbox_id,) = queued[0]

    _run(outbox_id)
    (row,) = await _outbox(db_session)
    assert handler.seen == [event_id]
    assert (row.status, row.attempts, row.last_error) == (
        OutboxStatus.DELIVERED,
        1,
        None,
    )
    assert row.delivered_at is not None


async def test_redelivered_task_does_not_run_the_handler_again(db_session, queued):
    handler = Recorder()
    register_handler("test_module.a", [TYPE], handler)
    _emit(db_session)
    await db_session.commit()
    (outbox_id,) = queued[0]

    _run(outbox_id)
    _run(outbox_id)
    assert len(handler.seen) == 1


async def test_task_ignores_a_missing_row(db_session):
    _run(uuid.uuid4())


async def test_handler_failing_twice_then_succeeding(db_session, queued, retries):
    handler = Recorder(fail_times=2)
    register_handler("test_module.a", [TYPE], handler)
    _emit(db_session)
    await db_session.commit()
    (outbox_id,) = queued[0]

    _run(outbox_id)
    _run(outbox_id)
    (row,) = await _outbox(db_session)
    assert (row.status, row.attempts) == (OutboxStatus.PENDING, 2)
    assert row.last_error == "RuntimeError: handler broke"
    assert [c["countdown"] for c in retries] == [60, 300]

    _run(outbox_id)
    (row,) = await _outbox(db_session)
    assert (row.status, row.attempts, row.last_error) == (
        OutboxStatus.DELIVERED,
        3,
        None,
    )


async def test_always_failing_handler_fails_after_five_others_still_run(
    db_session, queued, retries
):
    broken = Recorder(fail_times=99)
    fine = Recorder()
    register_handler("test_module.a_broken", [TYPE], broken)
    register_handler("test_module.b_fine", [TYPE], fine)
    event_id = _emit(db_session)
    await db_session.commit()
    broken_id, fine_id = (r.id for r in await _outbox(db_session))

    for _ in range(7):  # more runs than attempts: the row stops at 5
        _run(broken_id)
    _run(fine_id)

    broken_row, fine_row = await _outbox(db_session)
    assert (broken_row.status, broken_row.attempts) == (OutboxStatus.FAILED, 5)
    assert broken_row.last_error == "RuntimeError: handler broke"
    assert len(broken.seen) == 5
    assert [c["countdown"] for c in retries] == [60, 300, 1800, 7200]
    assert fine_row.status == OutboxStatus.DELIVERED
    assert fine.seen == [event_id]


async def test_handler_writes_are_undone_when_it_fails(db_session, queued, retries):
    """A failing handler's own changes roll back; the attempt is still counted."""

    def writes_then_fails(db, event):
        emit(db, OTHER, actor=Actor.system(), payload={"widget_id": uuid.uuid4()})
        db.flush()
        raise RuntimeError("after writing")

    register_handler("test_module.a", [TYPE], writes_then_fails)
    _emit(db_session)
    await db_session.commit()
    (outbox_id,) = queued[0]

    _run(outbox_id)
    db_session.expire_all()
    types = (await db_session.execute(select(DomainEvent.type))).scalars().all()
    assert types == [TYPE]
    (row,) = await _outbox(db_session)
    assert row.attempts == 1


async def test_unknown_handler_name_fails_the_row(db_session, queued):
    register_handler("test_module.a", [TYPE], Recorder())
    _emit(db_session)
    await db_session.commit()
    (outbox_id,) = queued[0]
    handlers_module._HANDLERS.clear()  # the handler was removed from the code

    _run(outbox_id)
    (row,) = await _outbox(db_session)
    assert row.status == OutboxStatus.FAILED
    assert "not registered" in row.last_error


def test_task_is_routed_to_events_queue():
    from app.workers.celery_app import celery_app

    route = celery_app.amqp.router.route({}, event_tasks.deliver_event.name)
    assert route["queue"].name == "events"
    assert "app.workers.event_tasks" in celery_app.conf.include


# ── Beat: sweep and cleanup (E4; criterion 5) ─────────────────────────────

from datetime import UTC, datetime, timedelta  # noqa: E402

from sqlalchemy import update  # noqa: E402


@pytest.fixture
def frozen(monkeypatch):
    """Freeze the tasks' clock; set `.now` to move it."""

    class Clock:
        now = datetime(2026, 11, 11, 12, 0, tzinfo=UTC)

    monkeypatch.setattr(event_tasks, "_now", lambda: Clock.now)
    return Clock


async def _set(db, outbox_id, **values):
    await db.execute(
        update(EventOutbox).where(EventOutbox.id == outbox_id).values(**values)
    )
    await db.commit()


async def test_sweep_requeues_only_pending_rows_older_than_a_minute(
    db_session, queued, frozen
):
    for name in ("test_module.a", "test_module.b", "test_module.c", "test_module.d"):
        register_handler(name, [TYPE], Recorder())
    _emit(db_session)
    await db_session.commit()
    old, fresh, delivered, failed = (r.id for r in await _outbox(db_session))
    long_ago = frozen.now - timedelta(minutes=5)
    await _set(db_session, old, next_attempt_at=long_ago)
    await _set(db_session, fresh, next_attempt_at=frozen.now - timedelta(seconds=30))
    await _set(
        db_session, delivered, next_attempt_at=long_ago, status=OutboxStatus.DELIVERED
    )
    await _set(db_session, failed, next_attempt_at=long_ago, status=OutboxStatus.FAILED)
    queued.clear()

    event_tasks.sweep_outbox.run()
    assert queued == [[str(old)]]
    # Re-queued rows wait another minute before the next sweep sends them again.
    (row,) = (r for r in await _outbox(db_session) if r.id == old)
    assert row.next_attempt_at == frozen.now
    event_tasks.sweep_outbox.run()
    assert queued == [[str(old)]]


async def test_row_committed_while_worker_was_down_is_delivered_later(
    db_session, monkeypatch, frozen
):
    """Criterion 5: queueing after commit failed; the sweep picks the row up."""
    handler = Recorder()
    register_handler("test_module.a", [TYPE], handler)

    def broker_down(*args, **kwargs):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(event_tasks.deliver_event, "apply_async", broker_down)
    event_id = _emit(db_session)
    await db_session.commit()  # does not raise
    (row,) = await _outbox(db_session)
    assert row.status == OutboxStatus.PENDING

    # The worker is back; the next sweep runs over a minute later.
    monkeypatch.setattr(
        event_tasks.deliver_event, "apply_async", lambda args=None, **kw: _run(args[0])
    )
    frozen.now = datetime.now(UTC) + timedelta(minutes=2)
    event_tasks.sweep_outbox.run()
    (row,) = await _outbox(db_session)
    assert row.status == OutboxStatus.DELIVERED
    assert handler.seen == [event_id]


async def test_cleanup_deletes_old_delivered_rows_and_no_events(
    db_session, queued, frozen
):
    for name in ("test_module.a", "test_module.b", "test_module.c", "test_module.d"):
        register_handler(name, [TYPE], Recorder())
    _emit(db_session)
    await db_session.commit()
    old, recent, old_failed, pending = (r.id for r in await _outbox(db_session))
    long_ago = frozen.now - timedelta(days=31)
    await _set(db_session, old, status=OutboxStatus.DELIVERED, delivered_at=long_ago)
    await _set(
        db_session,
        recent,
        status=OutboxStatus.DELIVERED,
        delivered_at=frozen.now - timedelta(days=29),
    )
    await _set(
        db_session, old_failed, status=OutboxStatus.FAILED, next_attempt_at=long_ago
    )
    await _set(db_session, pending, next_attempt_at=long_ago)

    event_tasks.cleanup_outbox.run()
    assert {r.id for r in await _outbox(db_session)} == {recent, old_failed, pending}
    assert len((await db_session.execute(select(DomainEvent))).all()) == 1


def test_beat_schedules_sweep_every_minute_and_daily_cleanup():
    from celery.schedules import crontab

    from app.workers.celery_app import celery_app

    schedule = {
        e["task"]: e["schedule"] for e in celery_app.conf.beat_schedule.values()
    }
    assert schedule[event_tasks.sweep_outbox.name] == 60.0
    cleanup = schedule[event_tasks.cleanup_outbox.name]
    assert isinstance(cleanup, crontab)
    for task in (event_tasks.sweep_outbox, event_tasks.cleanup_outbox):
        assert celery_app.amqp.router.route({}, task.name)["queue"].name == "events"
