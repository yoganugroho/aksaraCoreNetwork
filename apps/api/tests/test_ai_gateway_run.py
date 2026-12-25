"""
gateway.run() and the ledger in personal mode (SPEC-ai-gateway R1, R3, R4,
R8; task G4). Runs against the create_all test database; the provider is the
fake one, or a stub adapter where token counts matter.
"""

import hashlib
import io
import json
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_gateway import gateway, prices
from app.ai_gateway.gateway import EmbeddingRequest, Key, NoGatewayContextError
from app.ai_gateway.prompts import get_prompt
from app.ai_gateway.providers import ChatRequest, ChatResult
from app.ai_gateway.providers.fake import FakeProvider
from app.core.config import settings
from app.models import (
    ActorType,
    AIJob,
    AIJobType,
    AIProviderConfig,
    AIRun,
    AIRunStatus,
    Audience,
    Disposition,
    KeySource,
    Manuscript,
    ReviewComment,
    User,
)
from app.services.ai_provider_service import AIProviderService

from .recorded_answers import AGENT_TEMPLATES, record


@pytest.fixture(autouse=True)
def _ai_on(monkeypatch):
    """These tests are about AI calls, so AI is on even in `make test-api-ai-off`."""
    monkeypatch.setattr(settings, "feature_ai_reviewer", True)


AGENT_ANSWER = {
    "summary": "Fine.",
    "score": 7,
    "comments": [],
    "recommendation": "minor_revision",
    "recommendation_justification": "Small fixes.",
    "scores": {"overall": 7},
}


@pytest.fixture
def recordings(tmp_path):
    record(tmp_path, json.dumps(AGENT_ANSWER))
    record(tmp_path, json.dumps(AGENT_ANSWER), "review.system")
    record(
        tmp_path,
        json.dumps({"title": "T", "abstract": "A", "keywords": [], "authors": []}),
        "metadata.system",
    )
    return tmp_path


@pytest.fixture
def fake(recordings):
    f = FakeProvider(recordings)
    with gateway.fake_provider(f):
        yield f


@pytest.fixture
async def owner(db_session):
    user = User(email="owner@example.org", hashed_password="x", full_name="Owner")
    db_session.add(user)
    await db_session.flush()
    db_session.add(
        AIProviderConfig(
            owner_id=user.id,
            provider="fake",
            encrypted_api_key=AIProviderService().encrypt_key("fake-key"),
            preferred_model="fake-1",
            is_active=True,
        )
    )
    await db_session.commit()
    return user


async def _runs(db_session):
    rows = await db_session.execute(
        select(AIRun)
        .order_by(AIRun.created_at)
        .execution_options(populate_existing=True)
    )
    return rows.scalars().all()


def _ctx(owner, **fields):
    return gateway.context(
        assistant=fields.pop("assistant", "PERSONAL_REVIEW"),
        audience=Audience.OWNER,
        requester_type=ActorType.USER,
        requester_id=owner.id,
        **fields,
    )


REQ = ChatRequest(model="", system_prompt="S", prompt="P", template_id="review.system")


# ── run() ─────────────────────────────────────────────────────────────────


async def test_personal_run_resolves_the_key_and_writes_every_field(
    db_session, owner, fake
):
    # The manuscript must be the requester's (policy rule 2, G6).
    owned = Manuscript(
        owner_id=owner.id, file_path="m/p.pdf", original_filename="p.pdf"
    )
    db_session.add(owned)
    await db_session.commit()
    job, manuscript = uuid.uuid4(), owned.id
    template = get_prompt("review.system")
    req = ChatRequest(
        model="", system_prompt=template.text, prompt="P", template_id=template.id
    )
    with _ctx(owner, job_id=job, manuscript_id=manuscript):
        result = gateway.run(req, template=template)
    assert result.text == json.dumps(AGENT_ANSWER)
    # The model came from the config, since the request left it empty.
    assert fake.received[0].model == "fake-1"

    (run,) = await _runs(db_session)
    sent = fake.body(fake.received[0])
    expected_hash = hashlib.sha256(
        json.dumps(
            {"provider": "fake", "body": sent}, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()
    assert (
        run.assistant, run.audience, run.requester_type, run.requester_id,
        run.job_id, run.manuscript_id, run.journal_id,
    ) == ("PERSONAL_REVIEW", Audience.OWNER, ActorType.USER, owner.id, job, manuscript, None)  # fmt: skip
    assert (run.provider, run.model, run.key_source) == (
        "fake",
        "fake-1",
        KeySource.USER,
    )
    assert (run.prompt_template_id, run.prompt_template_version) == ("review.system", 1)
    assert run.input_hash == expected_hash
    assert (run.status, run.reason, run.output) == (
        AIRunStatus.SUCCEEDED,
        None,
        result.text,
    )
    assert (run.tokens_in, run.tokens_out, run.cost_usd) == (None, None, None)
    assert run.latency_ms is not None and run.latency_ms >= 0
    assert run.disposition == Disposition.PENDING


async def test_a_provider_error_writes_a_failed_row_and_reraises(
    db_session, owner, fake
):
    with _ctx(owner), pytest.raises(LookupError):
        gateway.run(
            ChatRequest(
                model="m", system_prompt="", prompt="", template_id="nothing.recorded"
            )
        )
    (run,) = await _runs(db_session)
    assert (run.status, run.reason, run.output) == (
        AIRunStatus.FAILED,
        "LookupError",
        None,
    )


async def test_the_row_survives_the_callers_rollback(db_session, owner, fake):
    from app.ai_gateway.ledger import sessions

    caller = sessions()()
    caller.add(
        User(email="rolled-back@example.org", hashed_password="x", full_name="R")
    )
    caller.flush()
    try:
        with _ctx(owner):
            gateway.run(REQ)
    finally:
        # Always release the uncommitted users row: left open, its lock
        # blocks db_session's drop_all and the suite hangs.
        caller.rollback()
        caller.close()
    assert len(await _runs(db_session)) == 1
    assert (
        await db_session.execute(
            select(User).where(User.email == "rolled-back@example.org")
        )
    ).first() is None


async def test_a_call_without_context_is_refused(db_session, owner, fake):
    with pytest.raises(NoGatewayContextError):
        gateway.run(REQ, key=Key("fake", "m", "k", None, KeySource.USER))
    assert fake.received == []
    assert await _runs(db_session) == []


async def test_no_personal_key_is_a_refused_row(db_session, fake):
    stranger = User(email="nokey@example.org", hashed_password="x", full_name="N")
    db_session.add(stranger)
    await db_session.commit()
    with (
        _ctx(stranger),
        pytest.raises(gateway.AIPolicyRefused, match="No active AI provider"),
    ):
        gateway.run(REQ)
    (run,) = await _runs(db_session)
    assert (run.status, run.reason, run.provider) == (
        AIRunStatus.REFUSED,
        "no-key",  # SPEC-ai-gateway R2 rule 2
        None,
    )
    assert fake.received == []


# ── Cost ──────────────────────────────────────────────────────────────────


def test_price_table():
    assert prices.cost("openai", "gpt-4o", 1_000_000, 1_000_000) == Decimal("12.500000")
    assert prices.cost("openai", "gpt-4o", None, 10) is None
    assert prices.cost("openai", "no-such-model", 10, 10) is None
    assert (
        prices.cost("anthropic", "claude-3-7-sonnet-20250219", 1_000_000, 1_000_000)
        == Decimal("18.000000")
    )
    assert (
        prices.cost("anthropic", "claude-sonnet-5-5", 1_000_000, 1_000_000)
        == Decimal("12.000000")
    )
    assert prices.cost("ollama", "llama3.2", 1000, 1000) == Decimal("0")
    assert prices.cost("ollama", "llama3.3", 1000, 1000) == Decimal("0")
    assert prices.cost("ollama", "anything", None, None) == Decimal("0")
    for (provider, model), price in prices.PRICES.items():
        assert price.checked, (provider, model)


def test_default_models():
    from app.ai_gateway.keys import default_model

    assert default_model("openai") == "gpt-6.2-sol"
    assert default_model("anthropic") == "claude-sonnet-5-5"
    assert default_model("google") == "gemini-3.8-flash"
    assert default_model("openrouter") == "anthropic/claude-sonnet-5.5"
    assert default_model("ollama") == "gemma4"
    assert default_model("azure_openai") == "gpt-6.2-sol"


async def test_cost_is_recorded_from_the_table(db_session, owner, monkeypatch):
    class Stub:
        name = "openai"
        embedding_model = None

        def body(self, req):
            return {"model": req.model}

        def chat(self, req, *, api_key, base_url):
            return ChatResult("ok", 1000, 2000)

    monkeypatch.setattr(gateway, "get_adapter", lambda provider: Stub())
    with _ctx(owner):
        gateway.run(REQ, key=Key("openai", "gpt-4o", "k", None, KeySource.USER))
        gateway.run(REQ, key=Key("openai", "unknown-model", "k", None, KeySource.USER))
    known, unknown = await _runs(db_session)
    assert (known.tokens_in, known.tokens_out) == (1000, 2000)
    assert known.cost_usd == prices.cost("openai", "gpt-4o", 1000, 2000)
    assert unknown.cost_usd is None


# ── Embeddings ────────────────────────────────────────────────────────────


async def test_embedding_runs_store_no_output(db_session, owner, fake):
    with _ctx(owner, assistant="KB_EMBEDDING"):
        vector = gateway.run(EmbeddingRequest("chunk text"))
    assert len(vector) == 1536 and fake.embedded == ["chunk text"]
    (run,) = await _runs(db_session)
    assert (run.assistant, run.status, run.output, run.model) == (
        "KB_EMBEDDING",
        AIRunStatus.SUCCEEDED,
        None,
        "fake-embedding",
    )


async def test_a_provider_without_embeddings_writes_nothing(db_session, owner):
    with _ctx(owner, assistant="KB_EMBEDDING"):
        assert (
            gateway.run(
                EmbeddingRequest("t"),
                key=Key("anthropic", "m", "k", None, KeySource.USER),
            )
            == []
        )
    assert await _runs(db_session) == []


# ── The callers ────────────────────────────────────────────────


async def test_the_callers_go_through_the_gateway(db_session, owner, fake):
    from app.ai_review import metadata
    from app.services.kb_ingestion import _compute_embedding

    with _ctx(owner, assistant="METADATA_EXTRACTION"):
        metadata.extract(
            Key("fake", "fake-1", "k", None, KeySource.USER),
            metadata.PERSONAL_PROMPT,
            "Body text.",
        )
        assert _compute_embedding("q", "fake", "fake-1", "k") != []
        assert _compute_embedding("q", "openai", "gpt-4o", "") == []  # no key: no call
    chat, embed = await _runs(db_session)
    assert (chat.assistant, chat.prompt_template_id) == (
        "METADATA_EXTRACTION",
        "metadata.system",
    )
    assert embed.assistant == "KB_EMBEDDING"


# ── The pipeline (criterion 1) ────────────────────────────────────────────


async def _job(db_session, owner, job_type):
    manuscript = Manuscript(
        owner_id=owner.id,
        file_path="manuscripts/x/paper.pdf",
        original_filename="paper.pdf",
    )
    db_session.add(manuscript)
    await db_session.flush()
    job = AIJob(manuscript_id=manuscript.id, job_type=job_type)
    db_session.add(job)
    await db_session.commit()
    return manuscript, job


@pytest.fixture
def no_side_effects(monkeypatch):
    from app.services.storage_service import StorageService
    from app.ai_review import progress, text as ai_review_text

    monkeypatch.setattr(StorageService, "__init__", lambda self: None)
    monkeypatch.setattr(StorageService, "download_to_bytes", lambda self, key: b"%PDF")
    monkeypatch.setattr(
        ai_review_text,
        "extract_text",
        lambda data, name: {"title": "T", "abstract": "A", "full_text": "Body text."},
    )
    monkeypatch.setattr(progress, "publish", lambda *a, **k: None)


async def test_a_personal_review_writes_one_row_per_agent_call(
    db_session, owner, fake, no_side_effects
):
    from app.workers.ai_tasks import run_full_review

    manuscript, job = await _job(db_session, owner, AIJobType.FULL_REVIEW)
    result = run_full_review(
        job_id=str(job.id),
        manuscript_id=str(manuscript.id),
        file_path=manuscript.file_path,
        provider=None,
        model=None,
        guideline_text=None,
        owner_id=str(owner.id),
    )
    assert result["recommendation"] == "minor_revision"
    runs = await _runs(db_session)
    assert len(runs) == 6  # five specialists and the meta-reviewer
    for run in runs:
        assert (run.status, run.job_id, run.manuscript_id) == (
            AIRunStatus.SUCCEEDED,
            job.id,
            manuscript.id,
        )
        assert (run.assistant, run.audience, run.requester_id) == (
            "PERSONAL_REVIEW",
            Audience.OWNER,
            owner.id,
        )
        assert run.prompt_template_version == 1
    # Each agent sends its own instructions, and the ledger says which
    assert [r.prompt_template_id for r in runs] == list(AGENT_TEMPLATES)
    assert [r.system_prompt for r in fake.received] == [
        get_prompt(t).text for t in AGENT_TEMPLATES
    ]


async def test_extract_metadata_writes_one_row(
    db_session, owner, fake, no_side_effects
):
    from app.workers.ai_tasks import extract_metadata

    manuscript, job = await _job(db_session, owner, AIJobType.METADATA_EXTRACT)
    extract_metadata(
        job_id=str(job.id),
        manuscript_id=str(manuscript.id),
        file_path=manuscript.file_path,
        provider=None,
        model=None,
        owner_id=str(owner.id),
    )
    (run,) = await _runs(db_session)
    assert (run.assistant, run.prompt_template_id, run.job_id) == (
        "METADATA_EXTRACTION",
        "metadata.system",
        job.id,
    )
    # The fix of R8 reaches the real path: the metadata prompt is what's sent.
    assert fake.received[0].system_prompt == get_prompt("metadata.system", 1).text


# ── The knowledge-base upload route ───────────────────────────────────────


async def test_kb_upload_writes_ledger_rows_and_the_same_response(
    db_session, owner, fake
):
    from httpx import ASGITransport, AsyncClient

    from app.core.database import get_db
    from app.core.dependencies import get_current_user
    from app.main import create_app

    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: owner
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        r = await ac.post(
            "/kb/",
            files={
                "file": (
                    "notes.txt",
                    io.BytesIO(b"Some reviewer notes. " * 20),
                    "text/plain",
                )
            },
        )
    assert r.status_code == 201, r.text
    body = r.json()
    assert set(body) == {"id", "name", "chunk_count", "message"}
    assert body["message"] == f"Document indexed with {body['chunk_count']} chunks."
    runs = await _runs(db_session)
    assert len(runs) == body["chunk_count"] >= 1
    assert {(r.assistant, r.requester_id, r.status) for r in runs} == {
        ("KB_EMBEDDING", owner.id, AIRunStatus.SUCCEEDED)
    }


# Comments made by a review keep pointing at their job, as before.
async def test_review_comments_still_link_to_the_job(
    db_session, owner, fake, no_side_effects, recordings
):
    from app.workers.ai_tasks import run_full_review

    answer = dict(
        AGENT_ANSWER,
        comments=[{"content": "Clarify the method.", "section": "methods"}],
    )
    record(recordings, json.dumps(answer))
    manuscript, job = await _job(db_session, owner, AIJobType.FULL_REVIEW)
    run_full_review(
        job_id=str(job.id),
        manuscript_id=str(manuscript.id),
        file_path=manuscript.file_path,
        provider=None,
        model=None,
        guideline_text=None,
        owner_id=str(owner.id),
    )
    comments = (await db_session.execute(select(ReviewComment))).scalars().all()
    assert comments and all(c.job_id == job.id for c in comments)


def test_ledger_sessions_are_separate_from_callers():
    from app.ai_gateway.ledger import sessions

    a, b = sessions()(), sessions()()
    assert isinstance(a, Session) and a is not b
    a.close()
    b.close()
