"""
Lists must not run queries per row: each reads 2 rows and then 10 with the
same number of queries. Real database (create_all); rows are inserted
directly.
"""

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import event

from app.core.config import settings
from app.core.dependencies import JournalAccess
from app.indexing.oai import protocol
from app.models import (
    CopyeditRound,
    File,
    FileStage,
    Journal,
    JournalMembership,
    Manuscript,
    ManuscriptVersion,
    Proof,
    RoleEnum,
    User,
)
from app.models.publishing import (
    Article,
    ArticleContributor,
    ArticleContributorAffiliation,
    ArticleReference,
    ArticleText,
    Issue,
)
from app.production import views as production_views
from app.publishing import public, service

DAY = datetime(2024, 5, 1, tzinfo=UTC)


class World:
    """A journal with one published issue and a production queue."""

    def __init__(self, db):
        self.db, self.n = db, 0

    async def setup(self):
        self.journal = Journal(
            name="Ecology", short_name="eco", issn_online="2049-3630"
        )
        self.admin = User(email="a@example.org", hashed_password="x", full_name="A")
        self.author = User(email="b@example.org", hashed_password="x", full_name="B")
        self.db.add_all([self.journal, self.admin, self.author])
        await self.db.flush()
        self.issue = Issue(
            journal_id=self.journal.id,
            volume=1,
            number="1",
            year=2024,
            status="PUBLISHED",
            published_at=DAY,
        )
        self.db.add_all(
            [
                self.issue,
                JournalMembership(
                    user_id=self.admin.id, journal_id=None, role=RoleEnum.SUPER_ADMIN
                ),
            ]
        )
        await self.db.commit()
        return self

    async def add(self, n: int) -> None:
        """n more articles and n more manuscripts in production."""
        for _ in range(n):
            self.n += 1
            await self._article(self.n)
            await self._manuscript(self.n)
        await self.db.commit()

    async def _article(self, i: int) -> None:
        a = Article(
            journal_id=self.journal.id,
            issue_id=self.issue.id,
            source="MANUAL",
            status="PUBLISHED",
            position=i,
            published_at=DAY,
            updated_at=DAY + timedelta(hours=i),
        )
        self.db.add(a)
        await self.db.flush()
        people = [
            ArticleContributor(
                article_id=a.id, position=p, display_name=f"Author {i}.{p}"
            )
            for p in range(3)
        ]
        self.db.add_all(
            [
                *people,
                ArticleText(article_id=a.id, language="en", title=f"Title {i}"),
                ArticleReference(article_id=a.id, position=0, raw=f"Reference {i}"),
            ]
        )
        await self.db.flush()
        self.db.add_all(
            ArticleContributorAffiliation(
                contributor_id=c.id, position=0, name=f"University {c.display_name}"
            )
            for c in people
        )

    async def _manuscript(self, i: int) -> None:
        m = Manuscript(
            owner_id=self.author.id,
            journal_id=self.journal.id,
            number=i,
            editorial_state="IN_PRODUCTION",
            file_path="x",
            original_filename="x.pdf",
        )
        self.db.add(m)
        await self.db.flush()
        v = ManuscriptVersion(manuscript_id=m.id, number=1, submitted_at=DAY)
        self.db.add(v)
        await self.db.flush()
        galley = File(
            manuscript_id=m.id,
            version_id=v.id,
            stage=FileStage.GALLEY,
            storage_key=str(uuid.uuid4()),
            original_filename="galley.pdf",
        )
        self.db.add(galley)
        await self.db.flush()
        self.db.add_all(
            [
                CopyeditRound(
                    manuscript_id=m.id,
                    version_id=v.id,
                    number=1,
                    status="APPROVED",
                    editor_file_id=galley.id,
                    editor_note="Please check",
                    answered_at=DAY,
                ),
                Proof(
                    manuscript_id=m.id,
                    galley_file_id=galley.id,
                    requested_at=DAY + timedelta(hours=i),
                ),
            ]
        )


@pytest.fixture
async def world(db_session):
    return await World(db_session).setup()


async def _contents(w: World) -> int:
    toc = await public.table_of_contents(w.db, "eco", w.issue.id)
    assert all(a["title"] and len(a["authors"]) == 3 for a in toc["articles"])
    return len(toc["articles"])


async def _issue_page(w: World) -> int:
    _, rows = await service.issue_detail(w.db, w.issue.id, w.admin)
    assert all(r["title"] for r in rows)
    return len(rows)


async def _queue(w: World) -> int:
    access = JournalAccess(w.admin, w.journal, frozenset(), True)
    rows = await production_views.queue(w.db, access)
    assert all(r["turn"] == "author" for r in rows)
    return len(rows)


def _harvest(prefix: str) -> Callable[[World], Awaitable[int]]:
    async def read(w: World) -> int:
        query = [("verb", "ListRecords"), ("metadataPrefix", prefix)]
        return (await protocol.respond(w.db, query, "http://test/oai")).count(
            b"<metadata>"
        )

    return read


@pytest.mark.parametrize(
    "read",
    [
        pytest.param(_contents, id="table of contents"),
        pytest.param(_harvest("oai_dc"), id="OAI oai_dc"),
        pytest.param(_harvest("jats"), id="OAI jats"),
        pytest.param(_issue_page, id="issue page"),
        pytest.param(_queue, id="production queue"),
    ],
)
async def test_ten_rows_take_as_many_queries_as_two(world, monkeypatch, read: Any):
    monkeypatch.setattr(settings, "feature_jats_export", True)
    statements: list[str] = []
    event.listen(
        world.db.bind.sync_engine,
        "before_cursor_execute",
        lambda conn, cursor, statement, *rest: statements.append(statement),
    )

    async def queries(expected_rows: int) -> int:
        world.db.expunge_all()
        statements.clear()
        assert await read(world) == expected_rows
        return len(statements)

    await world.add(2)
    two = await queries(2)
    await world.add(8)
    assert await queries(10) == two
