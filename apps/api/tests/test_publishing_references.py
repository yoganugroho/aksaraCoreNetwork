"""
AI reference structuring (SPEC-publishing AI section, decision 3; task PB9).
The model drafts a structure for each reference string; the editor accepts
or discards each one, editing first if they like; only accepted ones are
stored, and the run's disposition says what became of the draft. Real
database (create_all); the fake provider answers.
"""

import json
import uuid

import pytest
from sqlalchemy import select

from app.ai_gateway import gateway
from app.ai_gateway.providers.fake import FakeProvider
from app.core.config import settings
from app.journal_setup import catalog as setup_catalog
from app.models import ArticleReference
from app.models.ai_provider_config import AIProviderConfig
from app.models.ai_run import AIRun, Audience, Disposition
from app.models.domain_event import DomainEvent
from app.publishing import events
from app.publishing import references as rs
from app.services.ai_provider_service import AIProviderService

from . import test_publishing_articles as _pb2

world, client, ready, stored = _pb2.world, _pb2.client, _pb2.ready, _pb2.stored
_issue, _schedule = _pb2._issue, _pb2._schedule

# The PB2 snapshot's references:
#   1. "Doe J. (2020) Carbon. Soil 1:1-2."
#   2. "Roe R. (2021) More carbon."
ANSWER = {
    "references": [
        {
            "n": 1,
            "authors": ["Doe, J."],
            "title": "Carbon",
            "container": "Soil",
            "year": "2020",
            "volume": "1",
            "issue": None,
            "pages": "1-2",
            "doi": None,
        },
        {
            "n": 2,
            "authors": ["Roe, R."],
            "title": "More carbon",
            "container": None,
            "year": "2021",
            "volume": None,
            "issue": None,
            "pages": None,
            # Made up: it isn't in the reference string, so it's dropped
            "doi": "10.9999/invented.42",
        },
    ]
}


@pytest.fixture
def fake(tmp_path):
    (tmp_path / rs.TEMPLATE_ID).mkdir()
    (tmp_path / rs.TEMPLATE_ID / "default.txt").write_text(json.dumps(ANSWER))
    f = FakeProvider(tmp_path)
    with gateway.fake_provider(f):
        yield f


@pytest.fixture
async def scheduled(ready, client, db_session, monkeypatch, fake):
    monkeypatch.setattr(settings, "feature_ai_reviewer", True)
    j = ready.journal
    j.ai_enabled, j.allowed_assistants, j.allowed_providers = (
        True,
        [rs.ASSISTANT],
        ["fake"],
    )
    db_session.add(
        AIProviderConfig(
            provider="fake",
            journal_id=j.id,
            encrypted_api_key=AIProviderService().encrypt_key("journal-key"),
            preferred_model="journal-model",
            is_active=True,
            is_default=True,
        )
    )
    await db_session.commit()
    issue = (await _issue(client, ready)).json()
    article = (await _schedule(client, ready, issue["id"])).json()
    ready.issue_id, ready.article_id = issue["id"], uuid.UUID(article["id"])
    return ready


def _url(w, tail=""):
    return f"/articles/{w.article_id}/references/structure{tail}"


async def _refs(db, article_id):
    found = await db.execute(
        select(ArticleReference)
        .where(ArticleReference.article_id == article_id)
        .order_by(ArticleReference.position)
        .execution_options(populate_existing=True)
    )
    return list(found.scalars())


async def _run(db, run_id):
    found = await db.execute(
        select(AIRun)
        .where(AIRun.id == run_id)
        .execution_options(populate_existing=True)
    )
    return found.scalar_one()


# ── Pure parts ────────────────────────────────────────────────────────────


def test_the_assistant_is_in_the_catalog():
    assert rs.ASSISTANT in [a.id for a in setup_catalog.ASSISTANTS]


def test_the_prompt_numbers_every_reference():
    prompt = rs.build_prompt(["Doe J. (2020) Carbon.", "Roe R. (2021) More."])
    assert "1. Doe J. (2020) Carbon." in prompt and "2. Roe R. (2021) More." in prompt


def test_drafts_keep_only_known_fields_and_real_dois():
    raws = [
        "Doe J. (2020) Carbon. https://doi.org/10.1234/ABC.5",
        "Roe R. (2021) More.",
    ]
    answer = json.dumps(
        {
            "references": [
                {"n": 1, "title": "Carbon", "doi": "10.1234/abc.5", "colour": "blue"},
                {"n": 2, "title": "More", "doi": "10.9999/made.up"},
                {"n": 7, "title": "Not one of ours"},
            ]
        }
    )
    drafts = rs.parse_answer(answer, raws)
    assert [d["position"] for d in drafts] == [1, 2]
    assert drafts[0]["doi"] == "10.1234/abc.5"  # in the string, case ignored
    assert "colour" not in drafts[0]["structured"]
    assert drafts[1]["doi"] is None  # not in the string: invented


def test_an_unreadable_answer_raises():
    with pytest.raises(rs.UnreadableAnswerError):
        rs.parse_answer("no json", ["x"])


# ── Drafting and deciding ─────────────────────────────────────────────────


async def test_drafting_stores_nothing(scheduled, client, db_session):
    w = scheduled
    r = await client.post(_url(w))
    assert r.status_code == 200, r.text
    body = r.json()
    assert [d["position"] for d in body["drafts"]] == [1, 2]
    assert body["drafts"][0]["structured"]["container"] == "Soil"
    assert body["drafts"][1]["doi"] is None
    run = await _run(db_session, uuid.UUID(body["run_id"]))
    assert (run.audience, run.assistant) == (Audience.STAFF, rs.ASSISTANT)
    assert all(ref.structured is None for ref in await _refs(db_session, w.article_id))


async def test_accepting_as_drafted_is_kept(scheduled, client, db_session):
    w = scheduled
    body = (await client.post(_url(w))).json()
    r = await client.post(
        _url(w, f"/{body['run_id']}/decide"), json={"accepted": body["drafts"]}
    )
    assert r.status_code == 200, r.text
    refs = await _refs(db_session, w.article_id)
    assert refs[0].structured["title"] == "Carbon" and refs[0].doi is None
    assert refs[1].structured["year"] == "2021"
    run = await _run(db_session, uuid.UUID(body["run_id"]))
    assert run.disposition == Disposition.KEPT
    # Deciding twice is refused
    again = await client.post(
        _url(w, f"/{body['run_id']}/decide"), json={"accepted": body["drafts"]}
    )
    assert again.status_code == 409


async def test_accepting_some_or_editing_is_edited(scheduled, client, db_session):
    w = scheduled
    body = (await client.post(_url(w))).json()
    first = {
        **body["drafts"][0],
        "structured": {**body["drafts"][0]["structured"], "pages": "1-3"},
    }
    r = await client.post(
        _url(w, f"/{body['run_id']}/decide"), json={"accepted": [first]}
    )
    assert r.status_code == 200
    refs = await _refs(db_session, w.article_id)
    assert refs[0].structured["pages"] == "1-3"
    assert refs[1].structured is None  # discarded: left as it was
    run = await _run(db_session, uuid.UUID(body["run_id"]))
    assert run.disposition == Disposition.EDITED


async def test_accepting_none_is_discarded(scheduled, client, db_session):
    w = scheduled
    body = (await client.post(_url(w))).json()
    r = await client.post(_url(w, f"/{body['run_id']}/decide"), json={"accepted": []})
    assert r.status_code == 200
    run = await _run(db_session, uuid.UUID(body["run_id"]))
    assert run.disposition == Disposition.DISCARDED


async def test_decide_checks_its_input(scheduled, client):
    w = scheduled
    body = (await client.post(_url(w))).json()
    url = _url(w, f"/{body['run_id']}/decide")
    bad_doi = {**body["drafts"][0], "doi": "not-a-doi"}
    assert (await client.post(url, json={"accepted": [bad_doi]})).status_code == 422
    unknown = {**body["drafts"][0], "position": 9}
    assert (await client.post(url, json={"accepted": [unknown]})).status_code == 422
    other = _url(w, f"/{uuid.uuid4()}/decide")
    assert (await client.post(other, json={"accepted": []})).status_code == 404


async def test_after_publishing_accepting_is_an_update(scheduled, client, db_session):
    w = scheduled
    from app.models import Article

    a = await db_session.get(Article, w.article_id)
    a.status, a.published_at = "PUBLISHED", a.created_at
    await db_session.commit()
    body = (await client.post(_url(w))).json()
    await client.post(
        _url(w, f"/{body['run_id']}/decide"), json={"accepted": body["drafts"]}
    )
    [ev] = (
        await db_session.execute(
            select(DomainEvent).where(DomainEvent.type == events.ARTICLE_UPDATED)
        )
    ).scalars()
    assert ev.payload["fields"] == ["references"]


async def test_refusals(scheduled, client, db_session, monkeypatch):
    w = scheduled
    w.journal.allowed_assistants = []
    await db_session.commit()
    assert (await client.post(_url(w))).status_code == 403
    w.journal.allowed_assistants = [rs.ASSISTANT]
    await db_session.commit()
    monkeypatch.setattr(settings, "feature_ai_reviewer", False)
    assert (await client.post(_url(w))).status_code == 403
    monkeypatch.setattr(settings, "feature_ai_reviewer", True)
    w.current = w.handler
    assert (await client.post(_url(w))).status_code == 403


async def test_nothing_to_structure(scheduled, client):
    w = scheduled
    await client.put(f"/articles/{w.article_id}", json={"references": []})
    assert (await client.post(_url(w))).status_code == 422


async def test_the_drafts_are_linked_to_their_own_run(
    scheduled, client, db_session, monkeypatch
):
    """The same person's second run finishes before the first is looked up."""
    call = rs._call

    def then_another(fields, prompt):
        answer = call(fields, prompt)
        call(fields, prompt)
        return answer

    monkeypatch.setattr(rs, "_call", then_another)
    body = (await client.post(_url(scheduled))).json()
    first = await db_session.scalar(
        select(AIRun.id)
        .where(AIRun.assistant == rs.ASSISTANT)
        .order_by(AIRun.created_at)
        .limit(1)
    )
    assert body["run_id"] == str(first)
