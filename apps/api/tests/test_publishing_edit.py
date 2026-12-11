"""
Editing an article, its DOI and `updated_at` (SPEC-publishing R3; task PB3).
Real database (create_all); storage is faked. Builds on PB2's fixtures.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.models import (
    Article,
    ArticleContributor,
    ArticleContributorAffiliation,
    ArticleReference,
    ArticleText,
)
from app.models.domain_event import DomainEvent
from app.models.manuscript import Manuscript
from app.publishing import events

from . import test_publishing_articles as _pb2

world, client, ready, stored = _pb2.world, _pb2.client, _pb2.ready, _pb2.stored
_issue, _schedule = _pb2._issue, _pb2._schedule
NOW = datetime.now(UTC)


@pytest.fixture
async def scheduled(ready, client):
    issue = (await _issue(client, ready)).json()
    article = (await _schedule(client, ready, issue["id"])).json()
    ready.issue_id, ready.article_id = issue["id"], uuid.UUID(article["id"])
    return ready


async def _edit(client, w, **body):
    return await client.put(f"/articles/{w.article_id}", json=body)


async def _stamp(db, article_id):
    """updated_at, after pushing it into the past so a bump is visible."""
    await db.execute(
        update(Article)
        .where(Article.id == article_id)
        .values(updated_at=NOW - timedelta(days=1))
    )
    await db.commit()
    return NOW - timedelta(days=1)


async def _updated_at(db, article_id):
    db.expire_all()
    return (await db.get(Article, article_id)).updated_at


async def _publish(db, article_id):
    await db.execute(
        update(Article)
        .where(Article.id == article_id)
        .values(status="PUBLISHED", published_at=NOW)
    )
    await db.commit()


# ── Editing (R3) ──────────────────────────────────────────────────────────


async def test_editing_texts_contributors_references_and_fields(
    scheduled, client, db_session
):
    w = scheduled
    r = await _edit(
        client,
        w,
        texts=[
            {"language": "en", "title": "Soil carbon under winter cover crops"},
            {"language": "id", "title": "Karbon tanah", "abstract": "Kami mengukur."},
        ],
        contributors=[
            {
                "display_name": "Carl Corresponding",
                "family_name": "Corresponding",
                "orcid_ref": "0000-0002-1825-0097",
                "is_corresponding": True,
                "affiliations": [{"name": "New University", "ror_id": "02mhbdp94"}],
            },
            {"display_name": "Dana Second"},
        ],
        references=["Only one reference now."],
        article_type="Research article",
        first_page="5",
        last_page="19",
        license_url="https://creativecommons.org/licenses/by-sa/4.0/",
    )
    assert r.status_code == 200, r.text
    assert (r.json()["first_page"], r.json()["article_type"]) == (
        "5",
        "Research article",
    )
    texts = {
        t.language: t.title
        for t in (await db_session.execute(select(ArticleText))).scalars()
    }
    assert texts == {"en": "Soil carbon under winter cover crops", "id": "Karbon tanah"}
    people = list(
        (
            await db_session.execute(
                select(ArticleContributor).order_by(ArticleContributor.position)
            )
        ).scalars()
    )
    assert [c.display_name for c in people] == ["Carl Corresponding", "Dana Second"]
    # The iD verified by sign-in on the manuscript stays verified when resent
    assert [c.orcid_verified for c in people] == [True, False]
    [aff] = (await db_session.execute(select(ArticleContributorAffiliation))).scalars()
    assert aff.name == "New University"
    [ref] = (await db_session.execute(select(ArticleReference))).scalars()
    assert ref.raw == "Only one reference now."
    # Scheduled, not yet public: no update event
    found = await db_session.execute(
        select(DomainEvent).where(DomainEvent.type == events.ARTICLE_UPDATED)
    )
    assert list(found.scalars()) == []


async def test_the_manuscript_is_never_changed(scheduled, client, db_session):
    w = scheduled
    stamp = select(Manuscript.updated_at).where(Manuscript.id == w.m.id)
    before = await db_session.scalar(stamp)
    snapshot = dict(w.v2.snapshot)
    await _edit(client, w, texts=[{"language": "en", "title": "Changed"}])
    assert await db_session.scalar(stamp) == before
    await db_session.refresh(w.v2)
    assert w.v2.snapshot == snapshot


async def test_a_machine_translated_text_keeps_its_flags_when_edited(
    scheduled, client, db_session
):
    w = scheduled
    db_session.add(
        ArticleText(
            article_id=w.article_id,
            language="id",
            title="Mesin",
            machine_translated=True,
        )
    )
    await db_session.commit()
    await _edit(
        client,
        w,
        texts=[
            {"language": "en", "title": "Soil carbon under cover crops"},
            {"language": "id", "title": "Diedit manusia"},
        ],
    )
    db_session.expire_all()
    t = await db_session.scalar(select(ArticleText).where(ArticleText.language == "id"))
    assert (t.title, t.machine_translated, t.approved_at) == (
        "Diedit manusia",
        True,
        None,
    )


async def test_edit_validation(scheduled, client):
    w = scheduled
    bad_orcid = [{"display_name": "X", "orcid_ref": "0000-0002-1825-0098"}]
    assert (await _edit(client, w, contributors=bad_orcid)).status_code == 422
    # Pages are already set from nothing; an article number on top is refused
    await _edit(client, w, first_page="1")
    assert (await _edit(client, w, article_number="e7")).status_code == 422
    assert (
        await _edit(client, w, article_number="e7", first_page=None)
    ).status_code == 200
    assert (await _edit(client, w, texts=[])).status_code == 422


async def test_moving_to_another_issue(scheduled, client, db_session):
    w = scheduled
    other = (await _issue(client, w, number="2")).json()
    r = await _edit(client, w, issue_id=other["id"])
    assert (r.status_code, r.json()["issue_id"]) == (200, other["id"])
    await _publish(db_session, w.article_id)
    r = await _edit(client, w, issue_id=w.issue_id)
    assert r.status_code == 409  # the issue of a published article doesn't change


async def test_editing_is_for_publishers(scheduled, client):
    scheduled.current = scheduled.handler
    r = await client.put(
        f"/articles/{scheduled.article_id}", json={"article_type": "x"}
    )
    assert r.status_code == 403
    r = await client.put(f"/articles/{uuid.uuid4()}", json={"article_type": "x"})
    assert r.status_code == 404


async def test_after_publishing_each_save_emits_the_changed_fields(
    scheduled, client, db_session
):
    w = scheduled
    await _publish(db_session, w.article_id)
    await _edit(client, w, first_page="2", references=["A new reference."])
    [ev] = (
        await db_session.execute(
            select(DomainEvent).where(DomainEvent.type == events.ARTICLE_UPDATED)
        )
    ).scalars()
    assert ev.payload["article_id"] == str(w.article_id)
    assert sorted(ev.payload["fields"]) == ["first_page", "references"]
    assert ev.manuscript_id == w.m.id


# ── updated_at (R3: the OAI datestamp) ────────────────────────────────────

WRITES = {
    "texts": lambda c, w: _edit(c, w, texts=[{"language": "en", "title": "New title"}]),
    "contributors": lambda c, w: _edit(c, w, contributors=[{"display_name": "Solo"}]),
    "affiliation": lambda c, w: _edit(
        c,
        w,
        contributors=[
            {"display_name": "Carl Corresponding", "affiliations": [{"name": "Moved"}]}
        ],
    ),
    "references": lambda c, w: _edit(c, w, references=["Changed reference."]),
    "fields": lambda c, w: _edit(c, w, article_type="Review"),
    "doi": lambda c, w: c.put(f"/articles/{w.article_id}/doi", json={"doi": "10.1234/x"}),
    "order": lambda c, w: c.put(
        f"/issues/{w.issue_id}/order", json={"article_ids": [str(w.article_id)]}
    ),
}


@pytest.mark.parametrize("write", list(WRITES))
async def test_every_write_bumps_updated_at(scheduled, client, db_session, write):
    w = scheduled
    before = await _stamp(db_session, w.article_id)
    r = await WRITES[write](client, w)
    assert r.status_code == 200, r.text
    assert await _updated_at(db_session, w.article_id) > before, write


# ── The DOI (R3) ──────────────────────────────────────────────────────────


async def test_set_doi(scheduled, client, db_session):
    w = scheduled
    url = f"/articles/{w.article_id}/doi"
    r = await client.put(url, json={"doi": "10.1234/ECO.2026.1"})
    assert (r.status_code, r.json()["doi"]) == (200, "10.1234/ECO.2026.1")
    assert (await client.put(url, json={"doi": "not-a-doi"})).status_code == 422

    # Unique ignoring case, across the instance
    other = (await _issue(client, w, number="3")).json()
    manual = (
        await client.post(
            f"/journals/{w.journal.id}/articles",
            data=_pb2._manual(other["id"]),
            files={"file": ("old.pdf", _pb2._pdf(), "application/pdf")},
        )
    ).json()
    r = await client.put(
        f"/articles/{manual['id']}/doi", json={"doi": "10.1234/eco.2026.1"}
    )
    assert r.status_code == 409

    # Refused once indexing has registered it
    a = await db_session.get(Article, w.article_id)
    a.doi_registered_at = NOW
    await db_session.commit()
    r = await client.put(url, json={"doi": "10.1234/eco.2026.2"})
    assert r.status_code == 409
    assert r.json()["detail"]["type"].endswith("/doi-registered")
    # Clearing it is refused too
    assert (await client.put(url, json={"doi": None})).status_code == 409


async def test_a_typed_orcid_id_is_never_verified(scheduled, client, db_session):
    w = scheduled
    await _edit(
        client,
        w,
        contributors=[{"display_name": "Eve", "orcid_ref": "0000-0001-5109-3700"}],
    )
    db_session.expire_all()
    c = await db_session.scalar(select(ArticleContributor))
    assert (c.orcid_id, c.orcid_verified) == ("0000-0001-5109-3700", False)


async def test_the_staff_detail_has_every_row(scheduled, client):
    w = scheduled
    r = await client.get(f"/articles/{w.article_id}")
    assert r.status_code == 200, r.text
    a = r.json()
    assert [t["title"] for t in a["texts"]] == ["Soil carbon under cover crops"]
    [c] = a["contributors"]
    assert (c["orcid_id"], c["orcid_verified"], len(c["affiliations"])) == (
        "0000-0002-1825-0097",
        True,
        2,
    )
    assert "email" not in c
    assert len(a["references"]) == 2
    assert [g["file_id"] for g in a["galleys"]] == [str(w.galley.id)]
    assert a["doi_registered"] is False
    w.current = w.handler
    assert (await client.get(f"/articles/{w.article_id}")).status_code == 403

