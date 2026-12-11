"""
Issues, scheduling and hand entry (SPEC-publishing R1, R2; task PB2). Real
database (create_all); storage is faked. Builds on the production tests'
world: a manuscript in production with a signed-off galley.
"""

import json
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.editorial_workflow import transitions
from app.events.registry import get_event_type
from app.files.pdf_anonymize import check_active_content
from app.models import (
    Article,
    ArticleContributor,
    ArticleContributorAffiliation,
    ArticleGalley,
    ArticleReference,
    ArticleText,
    Proof,
)
from app.models.domain_event import DomainEvent
from app.models.file import File, FileStage
from app.publishing import events

from . import test_production_copyedit as _copyedit
from . import test_production_galley as _galley
from .test_pdf_anonymize import _active_pdf

world, client = _copyedit.world, _copyedit.client
stored = _galley.stored  # the storage fake that keeps uploads
_pdf = _copyedit._pdf
NOW = datetime.now(UTC)

SNAPSHOT = {
    "texts": [
        {
            "language": "en",
            "title": "Soil carbon under cover crops",
            "abstract": "We measured soil carbon.",
            "keywords": ["soil", "carbon"],
        }
    ],
    "contributors": [
        {
            "position": 1,
            "given_name": "Carl",
            "family_name": "Corresponding",
            "display_name": "Carl Corresponding",
            "email": "carl@example.org",
            "orcid_id": "0000-0002-1825-0097",
            "orcid_verified": True,
            "credit_roles": ["Writing – original draft"],
            "is_corresponding": True,
            "user_id": None,
            "affiliations": [
                {"name": "University of Somewhere", "ror_id": "02mhbdp94"},
                {"name": "Field Station North", "ror_id": None},
            ],
        }
    ],
    "references": ["Doe J. (2020) Carbon. Soil 1:1-2.", "Roe R. (2021) More carbon."],
    "license": {
        "id": "CC-BY-4.0",
        "url": "https://creativecommons.org/licenses/by/4.0/",
    },
}


@pytest.fixture
async def ready(world, db_session):
    """In production, with a signed-off galley on the accepted version."""
    world.m.editorial_state = "IN_PRODUCTION"
    world.v2.snapshot = SNAPSHOT
    galley = File(
        manuscript_id=world.m.id,
        version_id=world.v2.id,
        stage=FileStage.GALLEY,
        storage_key=f"journals/{world.journal.id}/{uuid.uuid4()}",
        original_filename="galley.pdf",
        media_type="application/pdf",
    )
    db_session.add(galley)
    await db_session.flush()
    db_session.add(
        Proof(
            manuscript_id=world.m.id,
            galley_file_id=galley.id,
            status="SIGNED_OFF",
            requested_at=NOW,
            author_answered_at=NOW,
            signed_off_at=NOW,
        )
    )
    await db_session.commit()
    world.galley = galley
    world.current = world.manager
    return world


async def _issue(client, w, number="1", **kw):
    body = {"volume": 1, "number": number, "year": 2026, **kw}
    return await client.post(f"/journals/{w.journal.id}/issues", json=body)


async def _schedule(client, w, issue_id):
    return await client.post(
        f"/issues/{issue_id}/articles", json={"manuscript_id": str(w.m.id)}
    )


def _manual(issue_id, **over):
    article = {
        "issue_id": issue_id,
        "texts": [
            {"language": "en", "title": "A back-issue paper", "abstract": "Old."}
        ],
        "contributors": [
            {
                "given_name": "Ada",
                "family_name": "Author",
                "display_name": "Ada Author",
                "orcid_ref": "0000-0002-1825-0097",
                "affiliations": [{"name": "Old University"}],
            }
        ],
        "references": ["Ref one."],
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "first_page": "1",
        "last_page": "9",
        "article_type": "Research article",
        **over,
    }
    return {"article": json.dumps(article)}


async def _events(db, type_):
    found = await db.execute(select(DomainEvent).where(DomainEvent.type == type_))
    return list(found.scalars())


# ── Events ────────────────────────────────────────────────────────────────


def test_event_names_match_the_workflow_table():
    assert events.ARTICLE_SCHEDULED == transitions.ARTICLE_SCHEDULED
    assert events.ARTICLE_UNSCHEDULED == transitions.ARTICLE_UNSCHEDULED
    assert events.ARTICLE_PUBLISHED == transitions.ARTICLE_PUBLISHED
    for name in (
        events.ARTICLE_SCHEDULED,
        events.ARTICLE_UNSCHEDULED,
        events.ARTICLE_PUBLISHED,
        events.ARTICLE_UPDATED,
        events.ARTICLE_WITHDRAWN,
        events.ISSUE_PUBLISHED,
    ):
        assert get_event_type(name).author_visible, name


# ── Issues (R1) ───────────────────────────────────────────────────────────


async def test_issues(ready, client):
    w = ready
    r = await _issue(client, w, title="Spring")
    assert r.status_code == 201, r.text
    assert (r.json()["status"], r.json()["title"]) == ("DRAFT", "Spring")
    assert (await _issue(client, w)).status_code == 409
    w.current = w.eic
    assert (await _issue(client, w, number="2")).status_code == 201
    listed = (await client.get(f"/journals/{w.journal.id}/issues")).json()
    assert [i["number"] for i in listed] == ["2", "1"]  # newest first
    issue = (await client.get(f"/issues/{r.json()['id']}")).json()
    assert issue["articles"] == []


@pytest.mark.parametrize(("who", "status"), [("handler", 403), ("author", 403)])
async def test_only_managers_and_eics_run_issues(ready, client, who, status):
    issue = (await _issue(client, ready)).json()
    ready.current = getattr(ready, who)
    assert (await _issue(client, ready, number="9")).status_code == status
    assert (await client.get(f"/issues/{issue['id']}")).status_code == status


async def test_issue_validation(ready, client):
    assert (await _issue(client, ready, volume=0)).status_code == 422
    assert (await _issue(client, ready, year=99)).status_code == 422


# ── Scheduling an editorial article (R2) ──────────────────────────────────


async def test_scheduling_copies_the_accepted_version(ready, client, db_session):
    w = ready
    issue = (await _issue(client, w)).json()
    r = await _schedule(client, w, issue["id"])
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["source"], body["status"]) == ("EDITORIAL", "SCHEDULED")
    a = await db_session.get(Article, uuid.UUID(body["id"]))
    assert a.license_url == SNAPSHOT["license"]["url"]
    await db_session.refresh(w.m)
    assert w.m.editorial_state == "SCHEDULED"

    [text] = (await db_session.execute(select(ArticleText))).scalars()
    assert (text.language, text.title, text.keywords) == (
        "en",
        "Soil carbon under cover crops",
        ["soil", "carbon"],
    )
    [c] = (await db_session.execute(select(ArticleContributor))).scalars()
    assert (c.family_name, c.orcid_id, c.orcid_verified, c.is_corresponding) == (
        "Corresponding",
        "0000-0002-1825-0097",
        True,
        True,
    )
    affs = (
        await db_session.execute(
            select(ArticleContributorAffiliation).order_by(
                ArticleContributorAffiliation.position
            )
        )
    ).scalars()
    assert [(x.name, x.ror_id) for x in affs] == [
        ("University of Somewhere", "02mhbdp94"),
        ("Field Station North", None),
    ]
    refs = (
        await db_session.execute(
            select(ArticleReference).order_by(ArticleReference.position)
        )
    ).scalars()
    assert [x.raw for x in refs] == SNAPSHOT["references"]
    [link] = (await db_session.execute(select(ArticleGalley))).scalars()
    assert link.file_id == w.galley.id

    [ev] = await _events(db_session, events.ARTICLE_SCHEDULED)
    assert ev.payload == {"article_id": body["id"]}
    assert ev.manuscript_id == w.m.id
    assert (await client.get(f"/issues/{issue['id']}")).json()["articles"][0][
        "title"
    ] == "Soil carbon under cover crops"


async def test_scheduling_needs_a_signed_off_galley(ready, client, db_session):
    w = ready
    issue = (await _issue(client, w)).json()
    proof = await db_session.scalar(select(Proof))
    await db_session.delete(proof)
    await db_session.commit()
    r = await _schedule(client, w, issue["id"])
    assert r.status_code == 409
    assert r.json()["detail"]["type"].endswith("/no-signed-off-galley")


async def test_scheduling_refusals(ready, client, db_session):
    w = ready
    issue = (await _issue(client, w)).json()
    w.m.editorial_state = "IN_COPYEDIT"
    await db_session.commit()
    assert (await _schedule(client, w, issue["id"])).status_code == 409
    w.m.editorial_state = "IN_PRODUCTION"
    await db_session.commit()
    assert (await _schedule(client, w, str(uuid.uuid4()))).status_code == 404
    # Staff who are authors of the paper can't schedule it (path 9)
    w.current = w.staffauthor
    assert (await _schedule(client, w, issue["id"])).status_code == 409
    w.current = w.manager
    assert (await _schedule(client, w, issue["id"])).status_code == 201
    # one article per manuscript
    assert (await _schedule(client, w, issue["id"])).status_code == 409


async def test_no_scheduling_into_a_published_issue(ready, client, db_session):
    from app.models import Issue

    issue = (await _issue(client, ready)).json()
    row = await db_session.get(Issue, uuid.UUID(issue["id"]))
    row.status, row.published_at = "PUBLISHED", NOW
    await db_session.commit()
    r = await _schedule(client, ready, issue["id"])
    assert r.status_code == 409


# ── Hand entry (R2) ───────────────────────────────────────────────────────


async def test_hand_entered_article(ready, client, db_session, stored):
    w = ready
    issue = (await _issue(client, w)).json()
    r = await client.post(
        f"/journals/{w.journal.id}/articles",
        data=_manual(issue["id"]),
        files={"file": ("old.pdf", _active_pdf(), "application/pdf")},
    )
    assert r.status_code == 201, r.text
    a = await db_session.get(Article, uuid.UUID(r.json()["id"]))
    assert (a.source, a.manuscript_id, a.first_page) == ("MANUAL", None, "1")
    [link] = (await db_session.execute(select(ArticleGalley))).scalars()
    f = await db_session.get(File, link.file_id)
    assert (f.stage, f.article_id, f.manuscript_id) == (FileStage.GALLEY, a.id, None)
    assert check_active_content(stored[f.storage_key]) == []
    [c] = (await db_session.execute(select(ArticleContributor))).scalars()
    assert c.display_name == "Ada Author"
    [ev] = await _events(db_session, events.ARTICLE_SCHEDULED)
    assert ev.manuscript_id is None


async def test_hand_entry_refusals(ready, client):
    w = ready
    issue = (await _issue(client, w)).json()
    url = f"/journals/{w.journal.id}/articles"
    pdf = {"file": ("old.pdf", _pdf(), "application/pdf")}
    bad_orcid = [{"display_name": "X", "orcid_ref": "0000-0002-1825-0098"}]
    r = await client.post(
        url, data=_manual(issue["id"], contributors=bad_orcid), files=pdf
    )
    assert r.status_code == 422  # check digit (mod 11-2)
    both = _manual(issue["id"], article_number="e1")
    assert (await client.post(url, data=both, files=pdf)).status_code == 422
    docx = {"file": ("old.docx", b"PK\x03\x04" + b"\x00" * 64, "application/pdf")}
    assert (
        await client.post(url, data=_manual(issue["id"]), files=docx)
    ).status_code == 415
    w.current = w.handler
    assert (
        await client.post(url, data=_manual(issue["id"]), files=pdf)
    ).status_code == 403


# ── Unscheduling and order (R1, R2) ───────────────────────────────────────


async def test_unscheduling(ready, client, db_session):
    w = ready
    issue = (await _issue(client, w)).json()
    editorial = (await _schedule(client, w, issue["id"])).json()
    manual = (
        await client.post(
            f"/journals/{w.journal.id}/articles",
            data=_manual(issue["id"]),
            files={"file": ("old.pdf", _pdf(), "application/pdf")},
        )
    ).json()

    assert (await client.delete(f"/articles/{editorial['id']}")).status_code == 204
    await db_session.refresh(w.m)
    assert w.m.editorial_state == "IN_PRODUCTION"
    assert await db_session.get(Article, uuid.UUID(editorial["id"])) is None
    # The editorial galley file stays with the manuscript
    assert await db_session.get(File, w.galley.id) is not None
    [ev] = await _events(db_session, events.ARTICLE_UNSCHEDULED)
    assert ev.manuscript_id == w.m.id

    assert (await client.delete(f"/articles/{manual['id']}")).status_code == 204
    left = (
        await db_session.execute(select(File).where(File.article_id.is_not(None)))
    ).all()
    assert left == []
    # It can be scheduled again
    assert (await _schedule(client, w, issue["id"])).status_code == 201


async def test_a_published_article_isnt_unscheduled(ready, client, db_session):
    w = ready
    issue = (await _issue(client, w)).json()
    a = (await _schedule(client, w, issue["id"])).json()
    row = await db_session.get(Article, uuid.UUID(a["id"]))
    row.status, row.published_at = "PUBLISHED", NOW
    await db_session.commit()
    assert (await client.delete(f"/articles/{a['id']}")).status_code == 409


async def test_order(ready, client):
    w = ready
    issue = (await _issue(client, w)).json()
    a = (await _schedule(client, w, issue["id"])).json()
    url = f"/journals/{w.journal.id}/articles"
    pdf = {"file": ("old.pdf", _pdf(), "application/pdf")}
    b = (await client.post(url, data=_manual(issue["id"]), files=pdf)).json()
    listed = (await client.get(f"/issues/{issue['id']}")).json()["articles"]
    assert [x["id"] for x in listed] == [a["id"], b["id"]]  # in the order added
    r = await client.put(
        f"/issues/{issue['id']}/order", json={"article_ids": [b["id"], a["id"]]}
    )
    assert r.status_code == 200
    assert [x["id"] for x in r.json()["articles"]] == [b["id"], a["id"]]
    bad = await client.put(
        f"/issues/{issue['id']}/order", json={"article_ids": [a["id"]]}
    )
    assert bad.status_code == 422
