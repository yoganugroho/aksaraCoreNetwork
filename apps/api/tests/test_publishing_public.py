"""
The public read API and the PDF (SPEC-publishing R6; task PB5; criteria 4
and 5). No sign-in. Real database (create_all); storage is faked. Builds on
PB4's issue: an editorial and a hand-entered article.
"""

import json
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import update

from app.models import Article, ArticleText
from app.services.storage_service import StorageService

from . import test_publishing_publish as _pb4

world, client, ready, stored, issue = (
    _pb4.world,
    _pb4.client,
    _pb4.ready,
    _pb4.stored,
    _pb4.issue,
)
_issue = _pb4._issue
NOW = datetime.now(UTC)
EDITORIAL_PDF = b"%PDF-1.4 the editorial galley"


@pytest.fixture(autouse=True)
def readable(monkeypatch, stored):
    """Reading back what was stored; the editorial galley was made directly."""

    def open_object(self, key):
        data = stored.get(key, EDITORIAL_PDF)
        return iter([data]), len(data)

    monkeypatch.setattr(StorageService, "open_object", open_object)


@pytest.fixture
async def published(issue, client):
    assert (await client.post(f"/issues/{issue.issue_id}/publish")).status_code == 200
    issue.current = None  # nobody is signed in from here on
    return issue


def _base(w):
    return f"/public/journals/{w.journal.short_name}"


# ── Issues ────────────────────────────────────────────────────────────────


async def test_only_published_issues_are_listed(issue, client):
    w = issue
    assert (await client.get(f"{_base(w)}/issues")).json() == []
    assert (await client.get(f"{_base(w)}/issues/{w.issue_id}")).status_code == 404
    assert (await client.get(_base(w))).json()["has_issues"] is False
    await client.post(f"/issues/{w.issue_id}/publish")
    assert (await client.get(_base(w))).json()["has_issues"] is True
    [listed] = (await client.get(f"{_base(w)}/issues")).json()
    assert (
        listed["id"],
        listed["volume"],
        listed["number"],
        listed["article_count"],
    ) == (
        w.issue_id,
        1,
        "1",
        2,
    )


async def test_the_table_of_contents(published, client):
    w = published
    toc = (await client.get(f"{_base(w)}/issues/{w.issue_id}")).json()
    assert [a["id"] for a in toc["articles"]] == [str(w.editorial), str(w.manual)]
    first = toc["articles"][0]
    assert first["title"] == "Soil carbon under cover crops"
    assert first["authors"] == ["Carl Corresponding"]
    assert first["status"] == "PUBLISHED"


async def test_unknown_journal_or_another_journals_issue(published, client):
    w = published
    assert (await client.get("/public/journals/nope/issues")).status_code == 404
    other = f"/public/journals/{w.journal.short_name}x/issues/{w.issue_id}"
    assert (await client.get(other)).status_code == 404


# ── Articles ──────────────────────────────────────────────────────────────


async def test_a_published_article(published, client):
    w = published
    r = await client.get(f"{_base(w)}/articles/{w.editorial}")
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["status"] == "PUBLISHED"
    assert a["journal"] == {
        "short_name": w.journal.short_name,
        "name": w.journal.name,
        "issn_print": None,
        "issn_online": None,
        "publisher": None,
    }
    assert (a["issue"]["volume"], a["issue"]["number"], a["issue"]["year"]) == (
        1,
        "1",
        2026,
    )
    [text] = a["texts"]
    assert (text["language"], text["title"], text["keywords"]) == (
        "en",
        "Soil carbon under cover crops",
        ["soil", "carbon"],
    )
    [c] = a["contributors"]
    assert c["orcid"] == "https://orcid.org/0000-0002-1825-0097"
    assert c["orcid_verified"] is True
    assert [x["name"] for x in c["affiliations"]] == [
        "University of Somewhere",
        "Field Station North",
    ]
    assert c["affiliations"][0]["ror"] == "https://ror.org/02mhbdp94"
    assert [x["raw"] for x in a["references"]] == [
        "Doe J. (2020) Carbon. Soil 1:1-2.",
        "Roe R. (2021) More carbon.",
    ]
    assert a["pdf_url"].endswith(
        f"/j/{w.journal.short_name}/articles/{w.editorial}/pdf"
    )
    assert a["published_at"] and a["updated_at"]


async def test_no_email_in_any_public_response(published, client):
    """Criterion 4. The snapshot had the contributor's email; it never leaves."""
    w = published
    paths = [
        f"{_base(w)}/issues",
        f"{_base(w)}/issues/{w.issue_id}",
        f"{_base(w)}/articles/{w.editorial}",
        f"{_base(w)}/articles/{w.manual}",
    ]
    for path in paths:
        body = json.dumps((await client.get(path)).json())
        assert "@" not in body, path


async def test_a_scheduled_article_is_404(published, client, db_session):
    w = published
    w.current = w.manager
    other = (await _issue(client, w, number="2")).json()
    hand = (
        await client.post(
            f"/journals/{w.journal.id}/articles",
            data=_pb4._manual(other["id"]),
            files={"file": ("x.pdf", _pb4._pdf(), "application/pdf")},
        )
    ).json()
    w.current = None
    assert (await client.get(f"{_base(w)}/articles/{hand['id']}")).status_code == 404
    assert (
        await client.get(f"{_base(w)}/articles/{hand['id']}/pdf")
    ).status_code == 404
    assert (await client.get(f"{_base(w)}/articles/{uuid.uuid4()}")).status_code == 404


async def test_an_unapproved_machine_translation_isnt_public(
    published, client, db_session
):
    w = published
    db_session.add(
        ArticleText(
            article_id=w.editorial,
            language="id",
            title="Mesin",
            machine_translated=True,
        )
    )
    db_session.add(
        ArticleText(
            article_id=w.manual,
            language="id",
            title="Disetujui",
            machine_translated=True,
            approved_at=NOW,
        )
    )
    await db_session.commit()
    a = (await client.get(f"{_base(w)}/articles/{w.editorial}")).json()
    assert [t["language"] for t in a["texts"]] == ["en"]
    b = (await client.get(f"{_base(w)}/articles/{w.manual}")).json()
    approved = next(t for t in b["texts"] if t["language"] == "id")
    assert approved["machine_translated"] is True  # shown with its label (R7)


async def test_a_withdrawn_article_is_a_tombstone(published, client, db_session):
    w = published
    await db_session.execute(
        update(Article)
        .where(Article.id == w.manual)
        .values(
            status="WITHDRAWN",
            withdrawn_at=NOW,
            withdrawn_reason="Duplicate publication",
            doi="10.1234/old.1",
        )
    )
    await db_session.commit()
    r = await client.get(f"{_base(w)}/articles/{w.manual}")
    assert r.status_code == 410
    t = r.json()["tombstone"]
    assert (t["title"], t["doi"], t["withdrawn_reason"], t["authors"]) == (
        "A back-issue paper",
        "10.1234/old.1",
        "Duplicate publication",
        ["Ada Author"],
    )
    assert "contributors" not in t and "references" not in t
    assert (await client.get(f"{_base(w)}/articles/{w.manual}/pdf")).status_code == 410
    toc = (await client.get(f"{_base(w)}/issues/{w.issue_id}")).json()
    assert [a["status"] for a in toc["articles"]] == ["PUBLISHED", "WITHDRAWN"]


# ── The PDF (R6, criterion 5) ─────────────────────────────────────────────


async def test_the_pdf_is_streamed_under_the_articles_path(published, client, stored):
    w = published
    r = await client.get(f"{_base(w)}/articles/{w.editorial}/pdf")
    assert r.status_code == 200
    assert r.content == EDITORIAL_PDF
    assert r.headers["content-type"] == "application/pdf"
    assert (
        r.headers["content-disposition"]
        == f'inline; filename="{w.journal.short_name}-1-1-1.pdf"'
    )
    assert r.headers["cache-control"] == "public, max-age=86400"
    assert "location" not in r.headers
    r = await client.get(f"{_base(w)}/articles/{w.manual}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert r.headers["content-disposition"].endswith('-1-1-2.pdf"')
