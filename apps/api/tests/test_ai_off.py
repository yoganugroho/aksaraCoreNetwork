"""
Local-only and AI off (SPEC-ai-gateway R5; task G8, criterion 6).

- local_only: a run on the fake local provider succeeds; a cloud provider
  is refused
- AI off for the instance (FEATURE_AI_REVIEWER) or the journal (ai_enabled):
  the review and metadata endpoints return the refusal and queue nothing

`make test-api-ai-off` runs the whole suite with FEATURE_AI_REVIEWER=false;
the tests here set the flags they need themselves, so they pass either way.
"""

import json
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.ai_gateway import gateway
from app.ai_gateway.gateway import AIPolicyRefused
from app.ai_gateway.providers import ChatRequest
from app.ai_gateway.providers.fake import FakeProvider
from app.core.config import settings
from app.models import (
    ActorType,
    AIJob,
    AIProviderConfig,
    AIRun,
    AIRunStatus,
    Audience,
    Journal,
    Manuscript,
    User,
)
from app.services.ai_provider_service import AIProviderService

from .queued_tasks import on_queued

REQ = ChatRequest(model="", system_prompt="S", prompt="P", template_id="review.system")


@pytest.fixture
def fake(tmp_path):
    (tmp_path / "review.system").mkdir()
    (tmp_path / "review.system" / "default.txt").write_text(json.dumps({"ok": 1}))
    f = FakeProvider(tmp_path)
    with gateway.fake_provider(f):
        yield f


@pytest.fixture
def ai_on(monkeypatch):
    monkeypatch.setattr(settings, "feature_ai_reviewer", True)
    monkeypatch.setattr(settings, "feature_local_llm", True)


class World:
    pass


@pytest.fixture
async def w(db_session):
    w = World()
    w.db = db_session
    w.owner = User(email="owner@example.org", hashed_password="x", full_name="O")
    w.journal = Journal(
        name="J",
        short_name="jj",
        ai_enabled=True,
        ai_local_only=True,
        allowed_assistants=["REVIEW_ASSISTANT", "METADATA_EXTRACTION"],
        allowed_providers=[],
    )
    db_session.add_all([w.owner, w.journal])
    await db_session.flush()
    w.manuscript = Manuscript(
        owner_id=w.owner.id,
        journal_id=w.journal.id,
        editorial_state="SUBMITTED",
        file_path="m/j.pdf",
        original_filename="j.pdf",
    )
    w.personal = Manuscript(
        owner_id=w.owner.id, file_path="m/own.pdf", original_filename="own.pdf"
    )
    w.config = AIProviderConfig(
        provider="fake-local",
        journal_id=w.journal.id,
        encrypted_api_key=AIProviderService().encrypt_key("local-key"),
        preferred_model="llama-local",
        is_active=True,
        is_default=True,
    )
    db_session.add_all(
        [
            w.manuscript,
            w.personal,
            w.config,
            AIProviderConfig(
                provider="fake",
                owner_id=w.owner.id,
                encrypted_api_key=AIProviderService().encrypt_key("personal-key"),
                preferred_model="fake-1",
                is_active=True,
            ),
        ]
    )
    await db_session.commit()
    return w


def _journal_ctx(w):
    return gateway.context(
        assistant="REVIEW_ASSISTANT",
        audience=Audience.AUTHOR,
        requester_type=ActorType.USER,
        requester_id=w.owner.id,
        journal_id=w.journal.id,
        manuscript_id=w.manuscript.id,
    )


async def _runs(db):
    rows = await db.execute(
        select(AIRun)
        .order_by(AIRun.created_at)
        .execution_options(populate_existing=True)
    )
    return rows.scalars().all()


# ───────────────────────────────── local_only (criterion 6, first half) ──


async def test_local_only_runs_on_the_fake_local_provider(w, fake, ai_on):
    with _journal_ctx(w):
        gateway.run(REQ)
    assert [r.model for r in fake.received] == ["llama-local"]
    (run,) = await _runs(w.db)
    assert (run.status, run.provider, run.cost_usd) == (
        AIRunStatus.SUCCEEDED,
        "fake-local",
        Decimal("0"),
    )


async def test_local_only_refuses_a_cloud_provider(w, fake, ai_on):
    w.config.provider = "fake"  # the cloud stand-in
    await w.db.commit()
    with _journal_ctx(w), pytest.raises(AIPolicyRefused) as refused:
        gateway.run(REQ)
    assert refused.value.reason == "provider-not-allowed"
    assert fake.received == []


async def test_local_needs_local_models_on_for_the_instance(
    w, fake, ai_on, monkeypatch
):
    monkeypatch.setattr(settings, "feature_local_llm", False)
    with _journal_ctx(w), pytest.raises(AIPolicyRefused) as refused:
        gateway.run(REQ)
    assert refused.value.reason == "provider-not-allowed"
    assert fake.received == []


async def test_fake_local_cannot_be_saved_as_a_provider():
    from fastapi import HTTPException

    from app.services.ai_provider_service import _checked_base_url

    with pytest.raises(HTTPException) as refused:
        await _checked_base_url("fake-local", None)
    assert refused.value.status_code == 400


# ──────────────────────────── AI off at the API (criterion 6, second half) ──


@pytest.fixture
def queued(monkeypatch):
    from app.workers import ai_tasks

    calls = []
    for task in (ai_tasks.run_full_review, ai_tasks.extract_metadata):
        on_queued(monkeypatch, task, lambda *a: calls.append(a))
    return calls


async def _post(w, path):
    from app.core.database import get_db
    from app.core.dependencies import get_current_user
    from app.main import create_app

    app = create_app()

    async def _db():
        yield w.db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: w.owner
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        return await ac.post(path, json={})


def _paths(w):
    return [
        f"/manuscripts/{m.id}/{action}"
        for m in (w.manuscript, w.personal)
        for action in ("review", "extract-metadata")
    ]


async def test_instance_ai_off_refuses_every_assistant_endpoint(w, queued, monkeypatch):
    monkeypatch.setattr(settings, "feature_ai_reviewer", False)
    for path in _paths(w):
        r = await _post(w, path)
        assert r.status_code == 403, (path, r.text)
        assert r.json()["detail"]["reason"] == "ai-disabled"
    assert queued == []
    assert (await w.db.execute(select(AIJob))).first() is None


async def test_journal_ai_off_refuses_the_journal_endpoints(w, queued, ai_on):
    w.journal.ai_enabled = False
    await w.db.commit()
    for path in _paths(w)[:2]:  # the journal manuscript
        r = await _post(w, path)
        assert r.status_code == 403, (path, r.text)
        assert r.json()["detail"]["reason"] == "journal-ai-off"
    assert queued == []
