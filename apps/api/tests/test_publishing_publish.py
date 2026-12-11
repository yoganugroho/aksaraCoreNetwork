"""
The publish check, publishing an issue and withdrawal (SPEC-publishing R4,
R5; task PB4; criteria 1 and 2). Real database (create_all); storage is
faked. Builds on PB2's fixtures.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.journal_setup.service import has_public_content
from app.models import Article, ArticleGalley, ArticleText, Issue
from app.models.domain_event import DomainEvent
from app.models.journal import Journal
from app.models.manuscript import Manuscript
from app.publishing import catalog, events

from . import test_publishing_articles as _pb2

world, client, ready, stored = _pb2.world, _pb2.client, _pb2.ready, _pb2.stored
_issue, _schedule, _manual, _pdf = _pb2._issue, _pb2._schedule, _pb2._manual, _pb2._pdf
NOW = datetime.now(UTC)


@pytest.fixture
async def issue(ready, client):
    """A draft issue with the editorial article and a hand-entered one."""
    w = ready
    i = (await _issue(client, w)).json()
    w.issue_id = i["id"]
    w.editorial = uuid.UUID((await _schedule(client, w, i["id"])).json()["id"])
    w.manual = uuid.UUID(
        (
            await client.post(
                f"/journals/{w.journal.id}/articles",
                data=_manual(i["id"]),
                files={"file": ("old.pdf", _pdf(), "application/pdf")},
            )
        ).json()["id"]
    )
    return w


async def _check(client, w):
    return await client.get(f"/issues/{w.issue_id}/publish-check")


async def _publish(client, w):
    return await client.post(f"/issues/{w.issue_id}/publish")


async def _state(db, w):
    return await db.scalar(
        select(Manuscript.editorial_state).where(Manuscript.id == w.m.id)
    )


async def _events(db, type_):
    found = await db.execute(select(DomainEvent).where(DomainEvent.type == type_))
    return list(found.scalars())


# ── The check (R4) ────────────────────────────────────────────────────────


def test_the_check_is_data():
    assert [c.id for c in catalog.PUBLISH_CHECK] == [
        "title",
        "contributor",
        "license",
        "galley",
        "issue",
        "translation_approved",
    ]
    # Imported articles were published elsewhere: only the title applies
    assert catalog.IMPORT_CHECK == ("title",)


async def test_a_complete_issue_passes(issue, client):
    r = await _check(client, issue)
    assert r.status_code == 200
    assert r.json() == {
        "ready": True,
        "articles": [
            {"article_id": str(issue.editorial), "missing": []},
            {"article_id": str(issue.manual), "missing": []},
        ],
    }


async def test_missing_items_are_listed_per_article(issue, client, db_session):
    w = issue
    await db_session.execute(
        update(Article).where(Article.id == w.editorial).values(license_url=None)
    )
    link = await db_session.scalar(
        select(ArticleGalley).where(ArticleGalley.article_id == w.manual)
    )
    await db_session.delete(link)
    db_session.add(
        ArticleText(
            article_id=w.editorial,
            language="id",
            title="Mesin",
            machine_translated=True,
        )
    )
    await db_session.commit()
    body = (await _check(client, w)).json()
    assert body["ready"] is False
    assert {a["article_id"]: a["missing"] for a in body["articles"]} == {
        str(w.editorial): ["license", "translation_approved"],
        str(w.manual): ["galley"],
    }
    r = await _publish(client, w)
    assert r.status_code == 422
    errors = {e["field"]: e["message"] for e in r.json()["detail"]["errors"]}
    assert set(errors) == {f"articles.{w.editorial}", f"articles.{w.manual}"}
    # Nothing was published
    await db_session.refresh(await db_session.get(Issue, uuid.UUID(w.issue_id)))
    assert (await db_session.get(Issue, uuid.UUID(w.issue_id))).status == "DRAFT"


async def test_the_title_must_be_in_the_primary_language(issue, client, db_session):
    w = issue
    await db_session.execute(
        update(ArticleText)
        .where(ArticleText.article_id == w.manual)
        .values(language="fr")
    )
    await db_session.commit()
    missing = {
        a["article_id"]: a["missing"]
        for a in (await _check(client, w)).json()["articles"]
    }
    assert missing[str(w.manual)] == ["title"]


async def test_an_approved_translation_passes(issue, client, db_session):
    w = issue
    db_session.add(
        ArticleText(
            article_id=w.editorial,
            language="id",
            title="Mesin",
            machine_translated=True,
            approved_at=NOW,
        )
    )
    await db_session.commit()
    assert (await _check(client, w)).json()["ready"] is True


async def test_an_empty_issue_isnt_published(ready, client):
    i = (await _issue(client, ready, number="7")).json()
    r = await client.post(f"/issues/{i['id']}/publish")
    assert r.status_code == 422
    assert r.json()["detail"]["type"].endswith("/issue-empty")


# ── Publishing (R4) ───────────────────────────────────────────────────────


async def test_publishing_an_issue(issue, client, db_session):
    w = issue
    before = NOW - timedelta(days=1)
    await db_session.execute(update(Article).values(updated_at=before))
    await db_session.commit()
    r = await _publish(client, w)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["published_at"] is not None) == (
        "PUBLISHED",
        True,
    )
    for article_id in (w.editorial, w.manual):
        status, published_at, updated_at = (
            await db_session.execute(
                select(Article.status, Article.published_at, Article.updated_at).where(
                    Article.id == article_id
                )
            )
        ).one()
        assert (status, published_at is not None) == ("PUBLISHED", True)
        assert updated_at > before  # the OAI datestamp moves (R3)
    assert await _state(db_session, w) == "PUBLISHED"
    published = await _events(db_session, events.ARTICLE_PUBLISHED)
    assert {e.payload["article_id"] for e in published} == {
        str(w.editorial),
        str(w.manual),
    }
    [ev] = await _events(db_session, events.ISSUE_PUBLISHED)
    assert ev.payload == {"issue_id": w.issue_id}
    # Twice is refused; nothing more is added to it
    assert (await _publish(client, w)).status_code == 409
    r = await client.post(
        f"/issues/{w.issue_id}/articles", json={"manuscript_id": str(w.m.id)}
    )
    assert r.status_code == 409


async def test_publishing_is_for_publishers(issue, client):
    issue.current = issue.handler
    assert (await _publish(client, issue)).status_code == 403
    assert (await _check(client, issue)).status_code == 403


async def test_the_short_name_locks_once_published(issue, client, db_session):
    """Journal-setup delta 1: a journal with only hand-entered articles too."""
    other = Journal(name="Back issues only", short_name="back", primary_language="en")
    db_session.add(other)
    await db_session.flush()
    i = Issue(journal_id=other.id, volume=1, number="1", year=1999)
    db_session.add(i)
    await db_session.flush()
    a = Article(journal_id=other.id, issue_id=i.id, source="MANUAL")
    db_session.add(a)
    await db_session.commit()
    assert not await has_public_content(db_session, other.id)
    a.status, a.published_at = "PUBLISHED", NOW
    await db_session.commit()
    assert await has_public_content(db_session, other.id)


# ── Withdrawal (R5) ───────────────────────────────────────────────────────


async def test_withdrawing_a_published_article(issue, client, db_session):
    w = issue
    await _publish(client, w)
    url = f"/articles/{w.manual}/withdraw"
    assert (await client.post(url, json={"reason": " "})).status_code == 422
    before = NOW - timedelta(days=1)
    await db_session.execute(
        update(Article).where(Article.id == w.manual).values(updated_at=before)
    )
    await db_session.commit()
    r = await client.post(url, json={"reason": "Duplicate publication"})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["withdrawn_reason"]) == (
        "WITHDRAWN",
        "Duplicate publication",
    )
    stamp = select(Article.updated_at).where(Article.id == w.manual)
    assert await db_session.scalar(stamp) > before  # the OAI datestamp moves (R3)
    [ev] = await _events(db_session, events.ARTICLE_WITHDRAWN)
    assert ev.payload == {"article_id": str(w.manual)}
    assert (await client.post(url, json={"reason": "again"})).status_code == 409
    # Never deleted (ground rule 3)
    assert (await client.delete(f"/articles/{w.manual}")).status_code == 409
    assert await db_session.get(Article, w.manual) is not None


async def test_withdrawing_keeps_the_manuscript_published(issue, client, db_session):
    w = issue
    await _publish(client, w)
    await client.post(f"/articles/{w.editorial}/withdraw", json={"reason": "Error"})
    assert await _state(db_session, w) == "PUBLISHED"


async def test_a_scheduled_article_isnt_withdrawn(issue, client):
    r = await client.post(f"/articles/{issue.manual}/withdraw", json={"reason": "x"})
    assert r.status_code == 409
