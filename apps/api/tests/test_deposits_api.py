"""
An article's deposit attempts and the retry button (tasks/indexing X14), over
HTTP against the real database. Celery is replaced by a list.
"""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models import Article, DepositAttempt, Issue, Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.user import User
from app.workers import indexing_tasks

from .queued_tasks import on_queued

WHEN = datetime(2024, 5, 1, tzinfo=UTC)


class World:
    pass


@pytest.fixture
async def world(db_session):
    w = World()
    w.users = {
        name: User(email=f"{name}@example.org", hashed_password="x", full_name=name)
        for name in ("manager", "eic", "associate")
    }
    w.journal = Journal(name="Ecology", short_name="eco", primary_language="en")
    db_session.add_all([*w.users.values(), w.journal])
    await db_session.flush()
    for name, role in (
        ("manager", RoleEnum.JOURNAL_MANAGER),
        ("eic", RoleEnum.EDITOR_IN_CHIEF),
        ("associate", RoleEnum.ASSOCIATE_EDITOR),
    ):
        db_session.add(
            JournalMembership(
                user_id=w.users[name].id, journal_id=w.journal.id, role=role
            )
        )
    issue = Issue(
        journal_id=w.journal.id,
        volume=1,
        year=2024,
        status="PUBLISHED",
        published_at=WHEN,
    )
    db_session.add(issue)
    await db_session.flush()
    w.article = Article(
        journal_id=w.journal.id,
        issue_id=issue.id,
        source="MANUAL",
        status="PUBLISHED",
        published_at=WHEN,
    )
    db_session.add(w.article)
    await db_session.commit()
    w.current = w.users["manager"]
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


@pytest.fixture
def sent(monkeypatch):
    queued = []
    for name in ("crossref_deposit", "doaj_push"):
        task = getattr(indexing_tasks, name)
        on_queued(monkeypatch, task, lambda *a, n=name: queued.append((n, *a)))
    return queued


async def _attempt(db, w, target, status, minutes_ago, **kw):
    row = DepositAttempt(
        article_id=w.article.id,
        target=target,
        status=status,
        created_at=datetime.now(UTC) - timedelta(minutes=minutes_ago),
        **kw,
    )
    db.add(row)
    await db.commit()
    return row


def _url(w, target=None):
    base = f"/articles/{w.article.id}/deposits"
    return f"{base}/{target}" if target else base


async def test_attempts_are_listed_newest_first_with_their_messages(
    client, world, db_session
):
    await _attempt(db_session, world, "CROSSREF", "FAILED", 30, messages=["No ISSN"])
    await _attempt(db_session, world, "CROSSREF", "REGISTERED", 10, doi="10.5555/eco.1")
    await _attempt(
        db_session, world, "DOAJ", "FAILED", 5, messages=["Check your DOAJ API key"]
    )

    res = await client.get(_url(world))
    assert res.status_code == 200
    rows = res.json()
    assert [(r["target"], r["status"]) for r in rows] == [
        ("DOAJ", "FAILED"),
        ("CROSSREF", "REGISTERED"),
        ("CROSSREF", "FAILED"),
    ]
    assert rows[0]["messages"] == ["Check your DOAJ API key"]
    assert "request_summary" not in rows[0]


async def test_an_editor_in_chief_sees_them_and_an_associate_editor_does_not(
    client, world
):
    world.current = world.users["eic"]
    assert (await client.get(_url(world))).status_code == 200
    world.current = world.users["associate"]
    assert (await client.get(_url(world))).status_code == 403
    assert (await client.post(_url(world, "crossref"))).status_code == 403


@pytest.mark.parametrize(
    ("target", "task"), [("crossref", "crossref_deposit"), ("doaj", "doaj_push")]
)
async def test_a_retry_makes_a_new_attempt_and_queues_it(
    client, world, db_session, sent, target, task
):
    old = await _attempt(db_session, world, target.upper(), "FAILED", 10)
    res = await client.post(_url(world, target))
    assert res.status_code == 201
    body = res.json()
    assert body["status"] == "PENDING" and body["target"] == target.upper()
    assert body["id"] != str(old.id)
    assert sent == [(task, body["id"])]
    rows = (await db_session.scalars(select(DepositAttempt))).all()
    assert len(rows) == 2


async def test_a_retry_while_one_is_in_flight_is_refused(
    client, world, db_session, sent
):
    await _attempt(db_session, world, "CROSSREF", "SUBMITTED", 1)
    res = await client.post(_url(world, "crossref"))
    assert res.status_code == 409
    assert sent == []


async def test_an_unpublished_article_cannot_be_deposited(
    client, world, db_session, sent
):
    world.article.status = "WITHDRAWN"
    world.article.withdrawn_at = WHEN
    world.article.withdrawn_reason = "Duplicate"
    await db_session.commit()
    assert (await client.post(_url(world, "doaj"))).status_code == 409
    assert sent == []


async def test_an_unknown_target_is_422(client, world):
    assert (await client.post(_url(world, "orcid"))).status_code == 422
