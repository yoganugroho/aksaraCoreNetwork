"""
enqueue(): work for a Celery task, saved with the caller's transaction
(app/services/task_queue.py) and sent by app/workers/queue_tasks.py.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, update

from app.events import UUID as UUID_FIELD
from app.events import Actor, emit, register_event_type, register_handler
from app.events import handlers as handlers_module
from app.events import registry as registry_module
from app.models import EventOutbox, QueuedTask
from app.services.task_queue import enqueue
from app.workers import (
    event_tasks,
    notification_tasks,
    pool_tasks,
    queue_tasks,
)

from .queued_tasks import on_queued

ARGS = ("journal", "job", "cancel", {"reason": "editor of a secret paper"})


@pytest.fixture
def sent(monkeypatch):
    calls = []
    on_queued(monkeypatch, pool_tasks.tell_arn, lambda *a: calls.append(a))
    return calls


async def _rows(db):
    found = await db.execute(
        select(QueuedTask).execution_options(populate_existing=True)
    )
    return list(found.scalars())


async def _age(db, minutes):
    await db.execute(
        update(QueuedTask).values(
            created_at=datetime.now(UTC) - timedelta(minutes=minutes)
        )
    )
    await db.commit()


async def test_sent_once_after_the_commit(db_session, sent):
    enqueue(db_session, pool_tasks.tell_arn, *ARGS)
    await db_session.flush()
    assert sent == []
    await db_session.commit()
    assert sent == [ARGS]
    assert await _rows(db_session) == []


async def test_a_rollback_sends_nothing(db_session, sent):
    enqueue(db_session, pool_tasks.tell_arn, *ARGS)
    await db_session.flush()
    await db_session.rollback()
    await db_session.commit()
    assert sent == [] and await _rows(db_session) == []


async def test_a_savepoint_isnt_the_commit(db_session, sent):
    async with db_session.begin_nested():
        enqueue(db_session, pool_tasks.tell_arn, *ARGS)
    assert sent == []
    await db_session.commit()
    assert sent == [ARGS]


async def test_an_undone_savepoint_drops_only_its_own_work(db_session, sent):
    enqueue(db_session, pool_tasks.tell_arn, "outer")
    with pytest.raises(RuntimeError):
        async with db_session.begin_nested():
            enqueue(db_session, pool_tasks.tell_arn, "inner")
            await db_session.flush()
            raise RuntimeError
    await db_session.commit()
    assert sent == [("outer",)]


async def test_the_sweep_sends_what_the_broker_refused(db_session, sent, monkeypatch):
    def refused(args):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(queue_tasks.send_queued, "apply_async", refused)
    enqueue(db_session, pool_tasks.tell_arn, *ARGS)
    await db_session.commit()  # doesn't raise
    [row] = await _rows(db_session)
    assert "secret" not in row.args  # encrypted at rest

    queue_tasks.sweep_queued.run()  # under a minute old: its own message may be coming
    assert sent == []
    await _age(db_session, 2)
    queue_tasks.sweep_queued.run()
    queue_tasks.sweep_queued.run()
    assert sent == [ARGS]
    assert await _rows(db_session) == []


async def test_a_task_that_cant_be_sent_stays_and_doesnt_block_the_rest(
    db_session, sent, monkeypatch
):
    monkeypatch.setattr(queue_tasks.send_queued, "apply_async", lambda args: None)
    enqueue(db_session, pool_tasks.tell_arn, *ARGS)
    unknown = QueuedTask(id=uuid.uuid4(), task="app.workers.gone", args="unreadable")
    db_session.add(unknown)
    await db_session.commit()
    await _age(db_session, 2)
    queue_tasks.sweep_queued.run()
    assert sent == [ARGS]
    assert [r.id for r in await _rows(db_session)] == [unknown.id]


def test_the_sweep_runs_every_minute():
    from app.workers.celery_app import celery_app

    beat = celery_app.conf.beat_schedule["queue-sweep"]
    assert beat == {"task": queue_tasks.sweep_queued.name, "schedule": 60.0}
    # Longer than any retry countdown, or Redis hands the same task out twice
    longest = max(*event_tasks.RETRY_COUNTDOWNS, *notification_tasks.RETRY_COUNTDOWNS)
    assert celery_app.conf.broker_transport_options["visibility_timeout"] > longest


# ── The event outbox has its own table and hook: same rule ──────────────────


@pytest.fixture
def one_event(monkeypatch):
    monkeypatch.setattr(registry_module, "_REGISTRY", dict(registry_module._REGISTRY))
    monkeypatch.setattr(handlers_module, "_HANDLERS", dict(handlers_module._HANDLERS))
    register_event_type("test_module.widget.changed", {"widget_id": UUID_FIELD})
    register_handler("test_module.a", ["test_module.widget.changed"], print)
    return lambda db: emit(
        db,
        "test_module.widget.changed",
        actor=Actor.system(),
        payload={"widget_id": uuid.uuid4()},
    )


async def test_events_wait_for_the_real_commit(db_session, monkeypatch, one_event):
    sent = []
    monkeypatch.setattr(
        event_tasks.deliver_event, "apply_async", lambda args, **_: sent.append(args[0])
    )
    one_event(db_session)
    async with db_session.begin_nested():
        one_event(db_session)
    assert sent == []
    with pytest.raises(RuntimeError):
        async with db_session.begin_nested():
            raise RuntimeError
    await db_session.commit()
    rows = await db_session.scalars(select(EventOutbox.id))
    assert sorted(sent) == sorted(str(i) for i in rows)
    assert len(sent) == 2


async def test_redis_down_is_tried_once_per_save(db_session, monkeypatch, one_event):
    """Each try blocks the API for about half a second; the sweeps send it all."""
    tries = []

    def refused(args, **_):
        tries.append(args)
        raise ConnectionError("redis is down")

    monkeypatch.setattr(queue_tasks.send_queued, "apply_async", refused)
    monkeypatch.setattr(event_tasks.deliver_event, "apply_async", refused)
    for _ in range(3):
        enqueue(db_session, pool_tasks.tell_arn, *ARGS)
        one_event(db_session)
    await db_session.commit()
    assert len(tries) == 2  # the queue and the outbox
    assert len(await _rows(db_session)) == 3
    assert len(list(await db_session.scalars(select(EventOutbox.id)))) == 3


def test_the_api_sends_work_only_through_the_queue():
    """A task sent straight to Redis is lost when Redis is down. Workers may:
    Redis hands their own task out again if they stop."""
    app = Path(__file__).parents[1] / "app"
    direct = {
        str(f.relative_to(app))
        for f in app.rglob("*.py")
        if "workers" not in f.parts
        and re.search(r"\.(delay|apply_async)\(|send_task\(", f.read_text())
    }
    assert direct == {"services/task_queue.py", "events/service.py"}
