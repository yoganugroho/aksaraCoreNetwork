"""GET /jobs/{id}/stream: a review's progress, as the review page reads it."""

import json

import pytest
import redis.asyncio as aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models import AIJob, AIJobStatus, AIJobType, Manuscript, User


class FakeRedis:
    """Pub/sub without a server. `on_subscribe` runs just before the
    subscription counts; a stream still waiting after 3 reads fails."""

    def __init__(self, messages=(), on_subscribe=None):
        self.messages, self.on_subscribe = list(messages), on_subscribe
        self.idle = 0

    def pubsub(self):
        return self

    async def subscribe(self, channel):
        if self.on_subscribe:
            await self.on_subscribe()

    async def get_message(self, **_):
        if self.messages:
            return {"type": "message", "data": json.dumps(self.messages.pop(0))}
        self.idle += 1
        assert self.idle < 3, "the stream waits for an event that was already sent"

    async def unsubscribe(self, channel): ...
    async def close(self): ...
    async def aclose(self): ...


@pytest.fixture
async def job(db_session):
    owner = User(email="o@example.org", hashed_password="x", full_name="Owner")
    db_session.add(owner)
    await db_session.flush()
    m = Manuscript(
        owner_id=owner.id, file_path="x/paper.pdf", original_filename="paper.pdf"
    )
    db_session.add(m)
    await db_session.flush()
    row = AIJob(
        manuscript_id=m.id, job_type=AIJobType.FULL_REVIEW, status=AIJobStatus.RUNNING
    )
    db_session.add(row)
    await db_session.commit()
    row.owner = owner
    return row


async def _stream(monkeypatch, db_session, job, user, fake):
    monkeypatch.setattr(aioredis, "from_url", lambda *a, **k: fake)
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: user
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        r = await ac.get(f"/jobs/{job.id}/stream")
    assert r.headers["content-type"].startswith("text/event-stream")
    return [
        (event.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
        for event, data in (
            block.split("\n") for block in r.text.strip().split("\n\n") if block
        )
    ]


async def test_events_are_passed_on_until_the_review_ends(db_session, job, monkeypatch):
    started = {"event": "agent_started", "agent": "scope_agent", "step": 1}
    done = {"event": "review_complete", "recommendation": "accept"}
    sent = await _stream(
        monkeypatch, db_session, job, job.owner, FakeRedis([started, done, started])
    )
    assert [name for name, _ in sent] == ["agent_started", "review_complete"]
    assert sent[0][1] == {"agent": "scope_agent", "step": 1}


async def test_a_review_that_ends_while_connecting_is_still_reported(
    db_session, job, monkeypatch
):
    async def finish():
        async with async_sessionmaker(db_session.bind)() as worker:
            await worker.execute(update(AIJob).values(status=AIJobStatus.SUCCESS))
            await worker.commit()

    sent = await _stream(
        monkeypatch, db_session, job, job.owner, FakeRedis(on_subscribe=finish)
    )
    assert [name for name, _ in sent] == ["review_complete"]


async def test_only_the_owner_can_watch(db_session, job, monkeypatch):
    other = User(email="x@example.org", hashed_password="x", full_name="Other")
    done = [{"event": "review_complete"}]
    db_session.add(other)
    await db_session.commit()
    sent = await _stream(monkeypatch, db_session, job, other, FakeRedis(done))
    assert sent == [("error", {"error": "Forbidden"})]
