"""
The policy check (SPEC-ai-gateway R2, R3; task G6). Every refusal: the
reason, a REFUSED row, nothing sent to the fake provider, no key decrypted.
Runs against the create_all test database.
"""

import json
import uuid
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.ai_gateway import gateway, policy
from app.ai_gateway.gateway import AIPolicyRefused, Key
from app.ai_gateway.providers import ChatRequest
from app.ai_gateway.providers.fake import FakeProvider
from app.core.config import settings
from app.models import (
    ActorType,
    AIJob,
    AIJobType,
    AIProviderConfig,
    AIRun,
    AIRunStatus,
    AnonStatus,
    Audience,
    File,
    FileComponent,
    FileStage,
    Journal,
    KeySource,
    Manuscript,
    ManuscriptVersion,
    QueuedTask,
    User,
)
from app.models.journal import BlindMode
from app.services.ai_provider_service import AIProviderService

from .recorded_answers import record
from .queued_tasks import on_queued

ANSWER = json.dumps(
    {
        "summary": "Fine.",
        "score": 7,
        "comments": [],
        "recommendation": "minor_revision",
        "recommendation_justification": "Small fixes.",
        "scores": {"overall": 7},
    }
)
REQ = ChatRequest(model="", system_prompt="S", prompt="P", template_id="review.system")


@pytest.fixture(autouse=True)
def _ai_on(monkeypatch):
    """These tests are about AI calls, so AI is on even in `make test-api-ai-off`."""
    monkeypatch.setattr(settings, "feature_ai_reviewer", True)


@pytest.fixture
def fake(tmp_path):
    record(tmp_path, ANSWER)
    record(tmp_path, ANSWER, "review.system")
    f = FakeProvider(tmp_path)
    with gateway.fake_provider(f):
        yield f


@pytest.fixture
def decrypted(monkeypatch):
    """The plaintext of every key decrypted."""
    seen = []
    original = AIProviderService.decrypt_key

    def spy(self, token):
        seen.append(original(self, token))
        return seen[-1]

    monkeypatch.setattr(AIProviderService, "decrypt_key", spy)
    return seen


def _config(**fields):
    return AIProviderConfig(
        provider="fake",
        encrypted_api_key=AIProviderService().encrypt_key(fields.pop("key")),
        is_active=True,
        **fields,
    )


class World:
    pass


@pytest.fixture
async def w(db_session):
    """An owner with a personal key and a journal manuscript; the journal
    allows the review assistant on the fake provider and has a default key."""
    w = World()
    w.db = db_session
    w.owner = User(email="owner@example.org", hashed_password="x", full_name="O")
    w.reviewer = User(email="rev@example.org", hashed_password="x", full_name="R")
    w.journal = Journal(
        name="J",
        short_name="jj",
        ai_enabled=True,
        allowed_assistants=["REVIEW_ASSISTANT", "METADATA_EXTRACTION"],
        allowed_providers=["fake"],
    )
    db_session.add_all([w.owner, w.reviewer, w.journal])
    await db_session.flush()
    w.personal = Manuscript(
        owner_id=w.owner.id, file_path="m/own.pdf", original_filename="own.pdf"
    )
    w.manuscript = Manuscript(
        owner_id=w.owner.id,
        journal_id=w.journal.id,
        editorial_state="SUBMITTED",
        file_path="m/j.pdf",
        original_filename="j.pdf",
    )
    db_session.add_all(
        [
            w.personal,
            w.manuscript,
            _config(owner_id=w.owner.id, key="personal-key", preferred_model="fake-1"),
            _config(
                journal_id=w.journal.id,
                key="journal-key",
                preferred_model="journal-model",
                is_default=True,
            ),
        ]
    )
    await db_session.flush()
    w.version = ManuscriptVersion(manuscript_id=w.manuscript.id, number=1)
    db_session.add(w.version)
    await db_session.commit()
    return w


async def _file(w, stage, anon_status=None, confirmed=False):
    f = File(
        id=uuid.uuid4(),
        manuscript_id=w.manuscript.id,
        version_id=w.version.id,
        stage=stage,
        component=FileComponent.MANUSCRIPT if stage == FileStage.SUBMISSION else None,
        storage_key=f"journals/{w.journal.id}/{uuid.uuid4()}",
        original_filename="paper.pdf",
        media_type="application/pdf",
        uploaded_by=w.owner.id,
        anon_status=anon_status,
        confirmed_at=datetime.now(UTC) if confirmed else None,
    )
    w.db.add(f)
    await w.db.commit()
    return f


def _journal_ctx(w, **fields):
    return gateway.context(
        **{
            "assistant": "REVIEW_ASSISTANT",
            "audience": Audience.AUTHOR,
            "requester_type": ActorType.USER,
            "requester_id": w.owner.id,
            "journal_id": w.journal.id,
            "manuscript_id": w.manuscript.id,
            **fields,
        }
    )


def _personal_ctx(w, **fields):
    return gateway.context(
        **{
            "assistant": "PERSONAL_REVIEW",
            "audience": Audience.OWNER,
            "requester_type": ActorType.USER,
            "requester_id": w.owner.id,
            "manuscript_id": w.personal.id,
            **fields,
        }
    )


async def _runs(db):
    rows = await db.execute(
        select(AIRun)
        .order_by(AIRun.created_at)
        .execution_options(populate_existing=True)
    )
    return rows.scalars().all()


async def _set_journal(w, **columns):
    for name, value in columns.items():
        setattr(w.journal, name, value)
    await w.db.commit()


# ── One test per rule of R2 (criterion 3) ─────────────────────────────────


async def _ai_off(w, monkeypatch):
    monkeypatch.setattr(settings, "feature_ai_reviewer", False)
    return _journal_ctx(w)


async def _not_my_manuscript(w, monkeypatch):
    return _personal_ctx(w, requester_id=w.reviewer.id)


async def _no_personal_key(w, monkeypatch):
    await w.db.execute(
        delete(AIProviderConfig).where(AIProviderConfig.owner_id == w.owner.id)
    )
    await w.db.commit()
    return _personal_ctx(w)


async def _journal_ai_off(w, monkeypatch):
    await _set_journal(w, ai_enabled=False)
    return _journal_ctx(w)


async def _assistant_not_allowed(w, monkeypatch):
    await _set_journal(w, allowed_assistants=["METADATA_EXTRACTION"])
    return _journal_ctx(w)


async def _no_journal_key(w, monkeypatch):
    await w.db.execute(
        delete(AIProviderConfig).where(AIProviderConfig.journal_id == w.journal.id)
    )
    await w.db.commit()
    return _journal_ctx(w)


async def _provider_not_allowed(w, monkeypatch):
    await _set_journal(w, allowed_providers=["openai"])
    return _journal_ctx(w)


async def _cloud_provider_on_local_only(w, monkeypatch):
    await _set_journal(w, ai_local_only=True)
    return _journal_ctx(w)


async def _no_consent_callback(w, monkeypatch):
    await _set_journal(w, author_consent_required=True)
    monkeypatch.setattr(policy, "author_consented", None)
    return _journal_ctx(w)


async def _author_said_no(w, monkeypatch):
    await _set_journal(w, author_consent_required=True)
    monkeypatch.setattr(policy, "author_consented", lambda db, m: False)
    return _journal_ctx(w)


async def _reviewer_without_blind_mode_callback(w, monkeypatch):
    monkeypatch.setattr(policy, "round_blind_mode", None)
    return _journal_ctx(w, audience=Audience.REVIEWER, requester_id=w.reviewer.id)


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        (_ai_off, "ai-disabled"),
        (_not_my_manuscript, "no-key"),
        (_no_personal_key, "no-key"),
        (_journal_ai_off, "journal-ai-off"),
        (_assistant_not_allowed, "assistant-not-allowed"),
        (_no_journal_key, "no-journal-key"),
        (_provider_not_allowed, "provider-not-allowed"),
        (_cloud_provider_on_local_only, "provider-not-allowed"),
        (_no_consent_callback, "no-author-consent"),
        (_author_said_no, "no-author-consent"),
        (_reviewer_without_blind_mode_callback, "blinded-input-required"),
    ],
)
async def test_each_rule_refuses_with_its_reason(
    w, fake, decrypted, monkeypatch, setup, reason
):
    ctx = await setup(w, monkeypatch)
    with ctx, pytest.raises(AIPolicyRefused) as refused:
        gateway.run(REQ)
    assert refused.value.reason == reason
    (run,) = await _runs(w.db)
    assert (run.status, run.reason, run.provider, run.key_source) == (
        AIRunStatus.REFUSED,
        reason,
        None,
        None,
    )
    assert fake.received == []
    assert decrypted == []


def test_every_reason_has_a_sentence():
    assert set(policy.REASONS) == {
        "ai-disabled", "no-key", "journal-ai-off", "assistant-not-allowed",
        "no-journal-key", "provider-not-allowed", "no-author-consent",
        "blinded-input-required",
    }  # fmt: skip


# ── Journal keys (criterion 4, second half) ───────────────────────────────


async def test_a_journal_run_uses_the_journal_key(w, fake, decrypted):
    with _journal_ctx(w):
        gateway.run(REQ)
    (run,) = await _runs(w.db)
    assert (run.status, run.key_source, run.model, run.journal_id) == (
        AIRunStatus.SUCCEEDED,
        KeySource.JOURNAL,
        "journal-model",
        w.journal.id,
    )
    assert decrypted == ["journal-key"]  # never the owner's personal key


async def test_a_journal_run_refuses_a_supplied_key(w, fake, decrypted):
    with _journal_ctx(w), pytest.raises(ValueError, match="journal's key only"):
        gateway.run(REQ, key=Key("fake", "m", "personal-key", None, KeySource.USER))
    assert fake.received == []
    assert await _runs(w.db) == []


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


async def test_a_journal_review_uses_the_journal_key_though_the_owner_has_one(
    w, fake, decrypted, no_side_effects
):
    from app.workers.ai_tasks import run_full_review

    job = AIJob(manuscript_id=w.manuscript.id, job_type=AIJobType.FULL_REVIEW)
    w.db.add(job)
    await w.db.commit()
    result = run_full_review(
        job_id=str(job.id),
        manuscript_id=str(w.manuscript.id),
        file_path=w.manuscript.file_path,
        provider=None,
        model="owner-choice",
        guideline_text=None,
        owner_id=str(w.owner.id),
    )
    assert result["recommendation"] == "minor_revision"
    runs = await _runs(w.db)
    assert len(runs) == 6
    assert {
        (r.assistant, r.audience, r.journal_id, r.key_source, r.model, r.status)
        for r in runs
    } == {
        (
            "REVIEW_ASSISTANT",
            Audience.AUTHOR,
            w.journal.id,
            KeySource.JOURNAL,
            "journal-model",
            AIRunStatus.SUCCEEDED,
        )
    }
    assert {r.model for r in fake.received} == {"journal-model"}
    assert "personal-key" not in decrypted


@pytest.mark.parametrize("journal", [True, False])
async def test_a_journal_review_skips_the_personal_knowledge_base(
    w, fake, no_side_effects, monkeypatch, journal
):
    from app.services import rag_retrieval
    from app.workers.ai_tasks import run_full_review

    searched = []
    monkeypatch.setattr(
        rag_retrieval, "retrieve_context", lambda **kw: searched.append(kw) or ""
    )
    manuscript = w.manuscript if journal else w.personal
    job = AIJob(manuscript_id=manuscript.id, job_type=AIJobType.FULL_REVIEW)
    w.db.add(job)
    await w.db.commit()
    run_full_review(
        job_id=str(job.id),
        manuscript_id=str(manuscript.id),
        file_path=manuscript.file_path,
        provider=None,
        model=None,
        guideline_text=None,
        owner_id=str(w.owner.id),
    )
    assert len(searched) == (0 if journal else 5)  # once per specialist agent
    assert {r.status for r in await _runs(w.db)} == {AIRunStatus.SUCCEEDED}


async def test_a_refused_review_job_fails_without_retrying(
    w, fake, decrypted, no_side_effects
):
    from app.workers.ai_tasks import run_full_review

    await _set_journal(w, ai_enabled=False)
    job = AIJob(manuscript_id=w.manuscript.id, job_type=AIJobType.FULL_REVIEW)
    w.db.add(job)
    await w.db.commit()
    result = run_full_review(
        job_id=str(job.id),
        manuscript_id=str(w.manuscript.id),
        file_path=w.manuscript.file_path,
        provider=None,
        model=None,
        guideline_text=None,
        owner_id=str(w.owner.id),
    )
    assert result == {"error": policy.REASONS["journal-ai-off"]}
    (run,) = await _runs(w.db)
    assert run.reason == "journal-ai-off"
    assert decrypted == []


# ── Double-blind reviewer input (criterion 5) ─────────────────────────────


@pytest.fixture
def double_blind(monkeypatch):
    monkeypatch.setattr(
        policy, "round_blind_mode", lambda db, m, r: BlindMode.DOUBLE_BLIND
    )


def _reviewer_ctx(w, file):
    return _journal_ctx(
        w,
        audience=Audience.REVIEWER,
        requester_id=w.reviewer.id,
        version_id=w.version.id,
        input_file_id=file.id,
    )


async def test_double_blind_refuses_the_original_submission(
    w, fake, decrypted, double_blind
):
    original = await _file(w, FileStage.SUBMISSION)
    with _reviewer_ctx(w, original), pytest.raises(AIPolicyRefused) as refused:
        gateway.run(REQ)
    assert refused.value.reason == "blinded-input-required"
    assert fake.received == [] and decrypted == []


async def test_double_blind_refuses_an_unconfirmed_review_copy(
    w, fake, decrypted, double_blind
):
    copy = await _file(w, FileStage.REVIEW_COPY, AnonStatus.CLEAN, confirmed=False)
    with _reviewer_ctx(w, copy), pytest.raises(AIPolicyRefused):
        gateway.run(REQ)
    assert fake.received == []


async def test_double_blind_accepts_the_confirmed_review_copy(
    w, fake, decrypted, double_blind
):
    copy = await _file(w, FileStage.REVIEW_COPY, AnonStatus.CLEAN, confirmed=True)
    with _reviewer_ctx(w, copy):
        gateway.run(REQ)
    (run,) = await _runs(w.db)
    assert (run.status, run.audience, run.input_file_id) == (
        AIRunStatus.SUCCEEDED,
        Audience.REVIEWER,
        copy.id,
    )


# ── At the API (R2; journal-setup criterion 7) ────────────────────────────


async def _post(w, path, body=None):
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
        return await ac.post(path, json=body or {})


async def test_starting_a_disallowed_review_is_a_403_problem(w, monkeypatch):
    from app.workers import ai_tasks

    queued = []
    on_queued(monkeypatch, ai_tasks.run_full_review, lambda *a: queued.append(a))
    await _set_journal(w, allowed_assistants=["METADATA_EXTRACTION"])

    r = await _post(w, f"/manuscripts/{w.manuscript.id}/review")

    assert r.status_code == 403, r.text
    problem = r.json()["detail"]
    assert problem["type"] == "https://aksara.science/errors/ai-policy-refused"
    assert (problem["status"], problem["reason"]) == (403, "assistant-not-allowed")
    assert queued == []
    assert (await w.db.execute(select(AIJob))).first() is None
    (run,) = await _runs(w.db)
    assert (run.status, run.reason, run.manuscript_id) == (
        AIRunStatus.REFUSED,
        "assistant-not-allowed",
        w.manuscript.id,
    )


async def test_an_allowed_review_is_queued(w, monkeypatch):
    from app.workers import ai_tasks

    queued = []
    on_queued(monkeypatch, ai_tasks.run_full_review, lambda *a: queued.append(a))

    r = await _post(w, f"/manuscripts/{w.manuscript.id}/review")

    assert r.status_code == 202, r.text
    assert len(queued) == 1
    assert await _runs(w.db) == []  # the check writes a row only when it refuses


@pytest.mark.parametrize(
    ("path", "task"), [("review", "run_full_review"), ("extract-metadata", None)]
)
async def test_a_job_started_while_redis_is_down_is_kept(w, monkeypatch, path, task):
    from app.workers import ai_tasks, queue_tasks

    def down(*a, **k):
        raise ConnectionError("redis is down")

    for queue in (
        ai_tasks.run_full_review,
        ai_tasks.extract_metadata,
        queue_tasks.send_queued,
    ):
        monkeypatch.setattr(queue, "apply_async", down)

    r = await _post(w, f"/manuscripts/{w.personal.id}/{path}")

    assert r.status_code == 202, r.text
    [row] = (await w.db.scalars(select(QueuedTask))).all()
    assert row.task == f"app.workers.ai_tasks.{task or 'extract_metadata'}"
    [job] = (await w.db.scalars(select(AIJob))).all()
    assert str(job.id) == r.json()["job_id"]
