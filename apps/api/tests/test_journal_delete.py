"""
DELETE /journals/{id} refuses a journal with submissions or public articles
(m2-domain-model ground rule 3: articles are never hard-deleted).
"""

from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models import Article, Issue
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.user import User

from . import test_publishing_public as _pb5

world, ready, stored, issue, published, readable = (
    _pb5.world,
    _pb5.ready,
    _pb5.stored,
    _pb5.issue,
    _pb5.published,
    _pb5.readable,
)
client = _pb5.client


@pytest.fixture
async def admin(db_session):
    user = User(email="root@admin.example.org", hashed_password="x", full_name="R")
    db_session.add(user)
    await db_session.flush()
    db_session.add(
        JournalMembership(user_id=user.id, journal_id=None, role=RoleEnum.SUPER_ADMIN)
    )
    await db_session.commit()
    return user


@pytest.fixture
async def as_admin(db_session, admin):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: admin
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def _articles(db) -> int:
    return await db.scalar(select(func.count()).select_from(Article))


async def test_a_journal_with_only_imported_articles_is_kept(db_session, as_admin):
    now = datetime.now(UTC)
    j = Journal(name="Old Journal", short_name="old")
    db_session.add(j)
    await db_session.flush()
    i = Issue(
        journal_id=j.id,
        volume=1,
        number="1",
        year=2020,
        status="PUBLISHED",
        published_at=now,
    )
    db_session.add(i)
    await db_session.flush()
    db_session.add(
        Article(
            journal_id=j.id,
            issue_id=i.id,
            source="OJS_IMPORT",
            status="PUBLISHED",
            published_at=now,
            doi="10.1234/old.1",
        )
    )
    await db_session.commit()

    r = await as_admin.delete(f"/journals/{j.id}")

    assert r.status_code == 409
    assert r.json()["detail"]["type"].endswith("/journal-has-content")
    assert await _articles(db_session) == 1


async def test_a_journal_with_submissions_is_409_not_500(
    published, db_session, as_admin
):
    before = await _articles(db_session)

    r = await as_admin.delete(f"/journals/{published.journal.id}")

    assert r.status_code == 409
    assert await _articles(db_session) == before


async def test_an_empty_journal_is_deleted(db_session, as_admin):
    j = Journal(name="Empty Journal", short_name="empty")
    db_session.add(j)
    await db_session.commit()

    r = await as_admin.delete(f"/journals/{j.id}")

    assert r.status_code == 204
    assert await db_session.get(Journal, j.id, populate_existing=True) is None
