"""
AI abstract translation (SPEC-publishing AI section, submissions M2 delta 1;
task PB8; criterion 8). Staff translate on an article; the author can in
their draft. Either way the text is machine-translated until a person
approves it, and an unapproved one blocks the submit and the publish.
Real database (create_all); the fake provider answers.
"""

import json
import uuid

import pytest
from sqlalchemy import select

from app.ai_gateway import gateway
from app.ai_gateway.providers.fake import FakeProvider
from app.core.config import settings
from app.journal_setup import catalog as setup_catalog
from app.models import ArticleText
from app.models.ai_provider_config import AIProviderConfig
from app.models.ai_run import AIRun, Audience, Disposition
from app.publishing import translation as tr
from app.services.ai_provider_service import AIProviderService

from . import test_publishing_articles as _pb2

world, client, ready, stored = _pb2.world, _pb2.client, _pb2.ready, _pb2.stored
_issue, _schedule = _pb2._issue, _pb2._schedule

ANSWER = {
    "title": "Karbon tanah di bawah tanaman penutup",
    "abstract": "Kami mengukur karbon tanah.",
    "keywords": ["tanah", "karbon"],
}


@pytest.fixture
def fake(tmp_path):
    (tmp_path / tr.TEMPLATE_ID).mkdir()
    (tmp_path / tr.TEMPLATE_ID / "default.txt").write_text(
        "```json\n" + json.dumps(ANSWER) + "\n```"
    )
    f = FakeProvider(tmp_path)
    with gateway.fake_provider(f):
        yield f


async def _allow(db, journal, monkeypatch):
    monkeypatch.setattr(settings, "feature_ai_reviewer", True)
    journal.other_languages = ["id"]
    journal.ai_enabled = True
    journal.allowed_assistants = [tr.ASSISTANT]
    journal.allowed_providers = ["fake"]
    db.add(
        AIProviderConfig(
            provider="fake",
            journal_id=journal.id,
            encrypted_api_key=AIProviderService().encrypt_key("journal-key"),
            preferred_model="journal-model",
            is_active=True,
            is_default=True,
        )
    )
    await db.commit()


@pytest.fixture
async def scheduled(ready, client, db_session, monkeypatch, fake):
    await _allow(db_session, ready.journal, monkeypatch)
    issue = (await _issue(client, ready)).json()
    article = (await _schedule(client, ready, issue["id"])).json()
    ready.issue_id, ready.article_id = issue["id"], uuid.UUID(article["id"])
    return ready


async def _runs(db):
    found = await db.execute(
        select(AIRun)
        .where(AIRun.assistant == tr.ASSISTANT)
        .order_by(AIRun.created_at)
        .execution_options(populate_existing=True)
    )
    return list(found.scalars())


async def _text(db, model, owner_id, language):
    found = await db.execute(
        select(model)
        .where(
            model.article_id == owner_id,
            model.language == language,
        )
        .execution_options(populate_existing=True)
    )
    return found.scalar_one_or_none()


# ── Pure parts ────────────────────────────────────────────────────────────


def test_the_assistant_is_in_the_catalog():
    assert tr.ASSISTANT in [a.id for a in setup_catalog.ASSISTANTS]


def test_the_prompt_holds_the_source_and_the_target_language():
    prompt = tr.build_prompt(
        {"title": "Soil carbon", "abstract": "We measured it.", "keywords": ["soil"]},
        "en",
        "id",
    )
    assert "Soil carbon" in prompt and "We measured it." in prompt and "soil" in prompt
    assert "Indonesian" in prompt and "English" in prompt


@pytest.mark.parametrize(
    "answer",
    [
        json.dumps(ANSWER),
        "```json\n" + json.dumps(ANSWER) + "\n```",
        "Here it is:\n" + json.dumps(ANSWER),
    ],
)
def test_the_answer_is_read_as_json(answer):
    assert tr.parse_answer(answer) == ANSWER


@pytest.mark.parametrize("answer", ["no json here", json.dumps({"title": 3})])
def test_an_unreadable_answer_raises(answer):
    with pytest.raises(tr.UnreadableAnswerError):
        tr.parse_answer(answer)


# ── Staff, on an article ──────────────────────────────────────────────────


async def test_translating_an_article(scheduled, client, db_session):
    w = scheduled
    r = await client.post(
        f"/articles/{w.article_id}/translations", json={"language": "id"}
    )
    assert r.status_code == 200, r.text
    t = await _text(db_session, ArticleText, w.article_id, "id")
    assert (t.title, t.abstract, t.keywords) == (
        ANSWER["title"],
        ANSWER["abstract"],
        ANSWER["keywords"],
    )
    assert (t.machine_translated, t.approved_at) == (True, None)
    [run] = await _runs(db_session)
    assert (run.audience, run.journal_id, t.ai_run_id) == (
        Audience.STAFF,
        w.journal.id,
        run.id,
    )
    # An unapproved translation blocks the publish (decision 9)
    check = (await client.get(f"/issues/{w.issue_id}/publish-check")).json()
    assert check["articles"][0]["missing"] == ["translation_approved"]

    r = await client.post(f"/articles/{w.article_id}/texts/id/approve")
    assert r.status_code == 200, r.text
    t = await _text(db_session, ArticleText, w.article_id, "id")
    assert t.approved_by == w.manager.id and t.approved_at is not None
    [run] = await _runs(db_session)
    assert run.disposition == Disposition.KEPT
    assert (await client.get(f"/issues/{w.issue_id}/publish-check")).json()["ready"]


async def test_an_edited_translation_is_recorded_as_edited(
    scheduled, client, db_session
):
    w = scheduled
    await client.post(f"/articles/{w.article_id}/translations", json={"language": "id"})
    await client.put(
        f"/articles/{w.article_id}",
        json={
            "texts": [
                {"language": "en", "title": "Soil carbon under cover crops"},
                {
                    "language": "id",
                    "title": "Karbon tanah (diedit)",
                    "abstract": "Diedit.",
                },
            ]
        },
    )
    await client.post(f"/articles/{w.article_id}/texts/id/approve")
    [run] = await _runs(db_session)
    assert run.disposition == Disposition.EDITED


async def test_translating_again_discards_the_earlier_run(
    scheduled, client, db_session
):
    w = scheduled
    for _ in range(2):
        r = await client.post(
            f"/articles/{w.article_id}/translations", json={"language": "id"}
        )
        assert r.status_code == 200
    first, second = await _runs(db_session)
    assert first.disposition == Disposition.DISCARDED
    t = await _text(db_session, ArticleText, w.article_id, "id")
    assert t.ai_run_id == second.id


async def test_translation_refusals(scheduled, client, db_session, monkeypatch):
    w = scheduled
    url = f"/articles/{w.article_id}/translations"
    assert (await client.post(url, json={"language": "fr"})).status_code == 422
    assert (
        await client.post(url, json={"language": "en"})
    ).status_code == 422  # primary
    # Approving a text that isn't machine-translated
    assert (
        await client.post(f"/articles/{w.article_id}/texts/en/approve")
    ).status_code == 409
    # The journal no longer allows the assistant: the gateway refuses (principle 3)
    w.journal.allowed_assistants = []
    await db_session.commit()
    assert (await client.post(url, json={"language": "id"})).status_code == 403
    # AI off on the instance (principle 4)
    w.journal.allowed_assistants = [tr.ASSISTANT]
    await db_session.commit()
    monkeypatch.setattr(settings, "feature_ai_reviewer", False)
    assert (await client.post(url, json={"language": "id"})).status_code == 403
    assert await _text(db_session, ArticleText, w.article_id, "id") is None
    w.current = w.handler
    assert (await client.post(url, json={"language": "id"})).status_code == 403


async def test_the_flags_travel_from_the_snapshot_to_the_article(
    ready, client, db_session
):
    """An approved author translation arrives approved; an article's own
    rows say it was machine-translated (submissions M2 delta 1)."""
    w = ready
    w.v2.snapshot = {
        **_pb2.SNAPSHOT,
        "texts": [
            *_pb2.SNAPSHOT["texts"],
            {
                "language": "id",
                "title": "Karbon tanah",
                "abstract": "Kami mengukur.",
                "keywords": ["tanah"],
                "machine_translated": True,
                "ai_run_id": None,
                "approved_at": "2026-11-18T08:00:00+00:00",
            },
        ],
    }
    await db_session.commit()
    issue = (await _issue(client, w)).json()
    article = (await _schedule(client, w, issue["id"])).json()
    t = await _text(db_session, ArticleText, uuid.UUID(article["id"]), "id")
    assert (t.machine_translated, t.approved_at is not None) == (True, True)
    en = await _text(db_session, ArticleText, uuid.UUID(article["id"]), "en")
    assert en.machine_translated is False


async def test_a_translation_is_linked_to_its_own_run(
    scheduled, client, db_session, monkeypatch
):
    """The same person's second run finishes before the first is looked up."""
    call = tr._call

    def then_another(fields, prompt):
        answer = call(fields, prompt)
        call(fields, prompt)
        return answer

    monkeypatch.setattr(tr, "_call", then_another)
    r = await client.post(
        f"/articles/{scheduled.article_id}/translations", json={"language": "id"}
    )
    assert r.status_code == 200, r.text
    own, _ = await _runs(db_session)
    t = await _text(db_session, ArticleText, scheduled.article_id, "id")
    assert t.ai_run_id == own.id
