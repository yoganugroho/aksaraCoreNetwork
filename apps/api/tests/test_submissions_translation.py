"""
The author's machine translation in a draft (submissions M2 delta 1; task
PB8): a machine-translated text stays labelled until the author approves it,
an unapproved one blocks the submit, and the flags travel with the snapshot
onto the article. Built on the submissions tests' world.
"""

import json

import pytest
from sqlalchemy import select

from app.ai_gateway import gateway
from app.ai_gateway.providers.fake import FakeProvider
from app.core.config import settings
from app.models.ai_provider_config import AIProviderConfig
from app.models.ai_run import AIRun, Audience
from app.models.manuscript_text import ManuscriptText
from app.models.manuscript_version import ManuscriptVersion
from app.publishing import translation as tr
from app.services.ai_provider_service import AIProviderService

from . import test_submissions_submit as _sub

world, client, storage = _sub.world, _sub.client, _sub.storage
_ready, _submit = _sub._ready, _sub._submit

ANSWER = {"title": "Judul", "abstract": "Abstrak.", "keywords": ["kata"]}


@pytest.fixture
def fake(tmp_path):
    """The fake provider, set in a sync fixture so the request sees it."""
    (tmp_path / tr.TEMPLATE_ID).mkdir()
    (tmp_path / tr.TEMPLATE_ID / "default.txt").write_text(json.dumps(ANSWER))
    with gateway.fake_provider(FakeProvider(tmp_path)):
        yield


@pytest.fixture
async def ai(world, db_session, monkeypatch, fake):
    monkeypatch.setattr(settings, "feature_ai_reviewer", True)
    j = world.journal
    j.other_languages = ["id"]
    j.ai_enabled, j.allowed_assistants = True, [tr.ASSISTANT]
    j.allowed_providers = ["fake"]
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


async def _text(db, mid, language):
    found = await db.execute(
        select(ManuscriptText)
        .where(ManuscriptText.manuscript_id == mid, ManuscriptText.language == language)
        .execution_options(populate_existing=True)
    )
    return found.scalar_one_or_none()


async def test_translate_approve_then_submit(world, client, db_session, ai):
    mid = await _ready(client, world)
    r = await client.post(f"/manuscripts/{mid}/translations", json={"language": "id"})
    assert r.status_code == 200, r.text
    t = await _text(db_session, mid, "id")
    assert (t.title, t.machine_translated, t.approved_at) == ("Judul", True, None)
    run = await db_session.scalar(select(AIRun).where(AIRun.assistant == tr.ASSISTANT))
    assert (run.audience, run.requester_id) == (Audience.AUTHOR, world.author.id)

    r = await _submit(client, mid)
    assert r.status_code == 422
    checks = [e["check"] for e in r.json()["detail"]["errors"]]
    assert checks == ["translation-approved"]

    # Editing it keeps the label; approving it lets the submit through
    await client.put(f"/manuscripts/{mid}/texts/id", json={"title": "Judul baru"})
    t = await _text(db_session, mid, "id")
    assert (t.title, t.machine_translated) == ("Judul baru", True)
    assert (
        await client.post(f"/manuscripts/{mid}/texts/id/approve")
    ).status_code == 200
    r = await _submit(client, mid)
    assert r.status_code == 200, r.text

    version = await db_session.scalar(
        select(ManuscriptVersion).where(
            ManuscriptVersion.manuscript_id == t.manuscript_id
        )
    )
    [snap] = [x for x in version.snapshot["texts"] if x["language"] == "id"]
    assert snap["machine_translated"] is True and snap["approved_at"]


async def test_only_the_submitter_translates_a_draft(world, client, ai):
    mid = await _ready(client, world)
    for who in (world.editor, world.manager, world.coauthor):
        world.current = who
        r = await client.post(f"/manuscripts/{mid}/translations", json={"language": "id"})
        assert r.status_code == 404, who.email
        r = await client.post(f"/manuscripts/{mid}/texts/id/approve")
        assert r.status_code == 404, who.email
