"""
The import write path in `publishing` (tasks/ojs-import OI5; SPEC-publishing
R2, SPEC-ojs-import R2-R4). Called by ojs-import's runner, which commits.
Real database (create_all); storage is faked. Builds on PB2's fixtures.
"""

import uuid
from datetime import UTC, date, datetime

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.models import Article, ArticleContributor, ArticleGalley, ArticleText, Issue
from app.models.deposit_attempt import DepositAttempt
from app.models.domain_event import DomainEvent
from app.publishing import events, service

from . import test_publishing_articles as _pb2

world, client, ready, stored = _pb2.world, _pb2.client, _pb2.ready, _pb2.stored
_pdf = _pb2._pdf

ISSUE = {
    "volume": 3,
    "number": "2",
    "year": 2019,
    "title": "Old issue",
    "cover_date": None,
}


def _fields(**over):
    return {
        "texts": [
            {
                "language": "en",
                "title": "An imported paper",
                "abstract": "Old.",
                "keywords": ["k"],
            },
            {
                "language": "id",
                "title": "Makalah impor",
                "abstract": None,
                "keywords": [],
            },
        ],
        "contributors": [
            {
                "given_name": "Ada",
                "family_name": "Lovelace",
                "display_name": "Ada Lovelace",
                "orcid_ref": "0000-0002-1825-0097",
                "credit_roles": [],
                "is_corresponding": True,
                "affiliations": [{"name": "Universitas Indonesia", "ror_id": None}],
            }
        ],
        "references": ["Doe J. (2001) A paper."],
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "article_type": "Research Articles",
        "doi": "10.5555/acn.1",
        "first_page": "11",
        "last_page": "19",
        "article_number": None,
        **over,
    }


async def _events(db, type_):
    found = await db.execute(select(DomainEvent).where(DomainEvent.type == type_))
    return list(found.scalars())


async def _rollback(db, w, *also):
    """As the runner does after a failed item; then reload what the test holds."""
    await db.rollback()
    for obj in (w.journal, w.manager, *also):
        await db.refresh(obj)


async def _import_issue(db, w, **over):
    issue = await service.import_issue(
        db, w.journal.id, w.manager, {**ISSUE, **over}, date(2019, 6, 1)
    )
    await db.commit()
    return issue


async def _import_article(db, w, issue, galley=True, **over):
    article = await service.import_article(
        db,
        issue,
        w.manager,
        _fields(**over),
        date(2019, 6, 15),
        galley=(_pdf(), "article.pdf") if galley else None,
    )
    await db.commit()
    return article


# ── Issues ────────────────────────────────────────────────────────────────


async def test_an_imported_issue_is_published_with_its_date(ready, db_session):
    w = ready
    issue = await _import_issue(db_session, w)
    assert (issue.status, issue.volume, issue.number, issue.title) == (
        "PUBLISHED",
        3,
        "2",
        "Old issue",
    )
    assert issue.published_at == datetime(2019, 6, 1, tzinfo=UTC)
    (event,) = await _events(db_session, events.ISSUE_PUBLISHED)
    assert event.payload == {"issue_id": str(issue.id)}
    with pytest.raises(HTTPException) as exc:  # same volume and number
        await service.import_issue(db_session, w.journal.id, w.manager, ISSUE, None)
    assert exc.value.status_code == 409


async def test_only_publishers_import(ready, db_session):
    w = ready
    with pytest.raises(HTTPException) as exc:
        await service.import_issue(db_session, w.journal.id, w.author, ISSUE, None)
    assert exc.value.status_code == 403


# ── Articles ──────────────────────────────────────────────────────────────


async def test_an_imported_article(ready, db_session, stored):
    w = ready
    issue = await _import_issue(db_session, w)
    article = await _import_article(db_session, w, issue)
    assert (article.source, article.status, article.issue_id) == (
        "OJS_IMPORT",
        "PUBLISHED",
        issue.id,
    )
    assert article.published_at == datetime(2019, 6, 15, tzinfo=UTC)
    assert (article.doi, article.first_page, article.article_type) == (
        "10.5555/acn.1",
        "11",
        "Research Articles",
    )
    texts = (
        await db_session.execute(
            select(ArticleText.language, ArticleText.title).where(
                ArticleText.article_id == article.id
            )
        )
    ).all()
    assert sorted(texts) == [("en", "An imported paper"), ("id", "Makalah impor")]
    person = await db_session.scalar(
        select(ArticleContributor).where(ArticleContributor.article_id == article.id)
    )
    assert (person.orcid_id, person.orcid_verified) == ("0000-0002-1825-0097", False)
    link = await db_session.scalar(
        select(ArticleGalley).where(ArticleGalley.article_id == article.id)
    )
    assert link is not None and len(stored) == 1
    (event,) = await _events(db_session, events.ARTICLE_PUBLISHED)
    assert event.payload == {"article_id": str(article.id)}  # ids only
    # nothing here deposits a DOI
    assert await db_session.scalar(select(func.count(DepositAttempt.id))) == 0


async def test_a_later_run_adds_to_an_imported_issue(ready, db_session, stored):
    w = ready
    issue = await _import_issue(db_session, w)
    await _import_article(db_session, w, issue)
    second = await _import_article(db_session, w, issue, doi="10.5555/acn.2")
    assert second.position == 1
    assert len(await _events(db_session, events.ISSUE_PUBLISHED)) == 1


async def test_only_the_title_is_checked(ready, db_session, stored):
    w = ready
    issue = await _import_issue(db_session, w)
    bare = await _import_article(
        db_session, w, issue, galley=False, contributors=[], license_url=None, doi=None
    )
    assert bare.status == "PUBLISHED"
    with pytest.raises(HTTPException) as exc:
        await service.import_article(
            db_session,
            issue,
            w.manager,
            _fields(doi=None, texts=[{"language": "en", "title": " "}]),
            None,
        )
    assert exc.value.status_code == 422


async def test_bad_fields_are_refused(ready, db_session):
    w = ready
    issue = await _import_issue(db_session, w)
    for over, code in (
        ({"article_number": "e1"}, 422),  # pages and an article number
        ({"doi": "not-a-doi"}, 422),
        ({"texts": []}, 422),
    ):
        with pytest.raises(HTTPException) as exc:
            await service.import_article(
                db_session, issue, w.manager, _fields(**over), None
            )
        assert exc.value.status_code == code, over
        await _rollback(db_session, w, issue)


async def test_a_doi_in_use_is_refused(ready, db_session, stored):
    w = ready
    issue = await _import_issue(db_session, w)
    await _import_article(db_session, w, issue)
    with pytest.raises(HTTPException) as exc:
        await service.import_article(
            db_session, issue, w.manager, _fields(doi="10.5555/ACN.1"), None
        )
    assert exc.value.status_code == 409


async def test_only_into_an_imported_issue(ready, client, db_session):
    w = ready
    draft = await service.import_issue(db_session, w.journal.id, w.manager, ISSUE, None)
    draft.status, draft.published_at = "DRAFT", None  # a hand-made draft
    await db_session.commit()
    with pytest.raises(HTTPException) as exc:
        await service.import_article(db_session, draft, w.manager, _fields(), None)
    assert exc.value.status_code == 409
    await _rollback(db_session, w, w.m)

    # a hand-made issue, published with its own articles
    r = await _pb2._issue(client, w, number="9")
    issue_id = r.json()["id"]
    await _pb2._schedule(client, w, issue_id)
    assert (await client.post(f"/issues/{issue_id}/publish")).status_code == 200
    made = await db_session.get(Issue, uuid.UUID(issue_id))
    with pytest.raises(HTTPException) as exc:
        await service.import_article(db_session, made, w.manager, _fields(), None)
    assert exc.value.status_code == 409


# ── Updating from a later export ──────────────────────────────────────────


async def test_an_update_changes_only_what_changed(ready, db_session, stored):
    w = ready
    issue = await _import_issue(db_session, w)
    article = await _import_article(db_session, w, issue)
    before = article.updated_at

    changed = await service.update_imported_article(
        db_session, article, w.manager, _fields()
    )
    await db_session.commit()
    assert changed == []
    assert (await db_session.get(Article, article.id)).updated_at == before
    assert await _events(db_session, events.ARTICLE_UPDATED) == []

    texts = _fields()["texts"]
    texts[0] = {**texts[0], "title": "An imported paper, corrected"}
    changed = await service.update_imported_article(
        db_session,
        article,
        w.manager,
        _fields(
            texts=texts, last_page="20", references=["Doe J. (2001) A paper.", "New."]
        ),
    )
    await db_session.commit()
    assert changed == ["last_page", "references", "texts"]
    await db_session.refresh(article)
    assert article.updated_at > before and article.last_page == "20"
    (event,) = await _events(db_session, events.ARTICLE_UPDATED)
    assert event.payload == {
        "article_id": str(article.id),
        "fields": ["last_page", "references", "texts"],
    }


async def test_an_update_of_the_doi(ready, db_session, stored):
    w = ready
    issue = await _import_issue(db_session, w)
    article = await _import_article(db_session, w, issue)
    changed = await service.update_imported_article(
        db_session, article, w.manager, _fields(doi="10.5555/acn.1b")
    )
    await db_session.commit()
    assert changed == ["doi"] and article.doi == "10.5555/acn.1b"


async def test_only_imported_articles_are_updated(ready, client, db_session):
    w = ready
    r = await _pb2._issue(client, w, number="8")
    scheduled = (await _pb2._schedule(client, w, r.json()["id"])).json()
    article = await db_session.get(Article, uuid.UUID(scheduled["id"]))
    with pytest.raises(HTTPException) as exc:
        await service.update_imported_article(db_session, article, w.manager, _fields())
    assert exc.value.status_code == 409
