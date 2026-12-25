"""
A failed AI job that will be tried again isn't "failed" yet: it goes back to
PENDING and nobody is told. Only the last attempt, or a refusal, fails it.
"""

import json
import uuid

import pytest
from celery.exceptions import Retry
from sqlalchemy import select, text

from app.ai_gateway import gateway
from app.ai_gateway.providers.fake import FakeProvider
from app.core.config import settings
from app.models import (
    AIJob,
    AIJobStatus,
    AIJobType,
    AIProviderConfig,
    Manuscript,
    User,
)
from app.models.manuscript import ManuscriptStatus
from app.schemas.manuscript import StartReviewRequest
from app.services.ai_provider_service import AIProviderService
from app.services.manuscript_service import ManuscriptService
from app.services.storage_service import StorageService
from app.ai_review import progress, reviews, text as ai_review_text
from app.workers import ai_tasks

from .crossing import crossing
from .recorded_answers import record

ANSWER = {
    "summary": "Fine.",
    "score": 7,
    "comments": [],
    "recommendation": "minor_revision",
    "scores": {"overall": 7},
}
TASKS = {
    "review": (ai_tasks.run_full_review, AIJobType.FULL_REVIEW, "review_failed"),
    "metadata": (
        ai_tasks.extract_metadata,
        AIJobType.METADATA_EXTRACT,
        "metadata_extraction_failed",
    ),
}


@pytest.fixture
def events(monkeypatch, tmp_path, db_session):
    """The progress events published, with AI on the fake provider."""
    monkeypatch.setattr(settings, "feature_ai_reviewer", True)
    monkeypatch.setattr(StorageService, "__init__", lambda self: None)
    monkeypatch.setattr(StorageService, "download_to_bytes", lambda self, key: b"%PDF")
    monkeypatch.setattr(
        ai_review_text, "extract_text", lambda *a: {"full_text": "Body text."}
    )
    published: list[str] = []
    monkeypatch.setattr(
        progress, "publish", lambda job, name, data: published.append(name)
    )
    for task, _, _ in TASKS.values():
        monkeypatch.setattr(task, "retry", lambda **_: Retry())
    record(tmp_path, json.dumps(ANSWER))
    record(tmp_path, json.dumps({"title": "T"}), "metadata.system")
    with gateway.fake_provider(FakeProvider(tmp_path)):
        yield published


async def _start(db, job_type):
    owner = User(email="o@example.org", hashed_password="x", full_name="Owner")
    db.add(owner)
    await db.flush()
    db.add(
        AIProviderConfig(
            owner_id=owner.id,
            provider="fake",
            encrypted_api_key=AIProviderService().encrypt_key("fake-key"),
            preferred_model="fake-1",
            is_active=True,
        )
    )
    m = Manuscript(
        owner_id=owner.id,
        file_path="manuscripts/x/paper.pdf",
        original_filename="paper.pdf",
        status=ManuscriptStatus.PROCESSING,
    )
    db.add(m)
    await db.flush()
    job = AIJob(manuscript_id=m.id, job_type=job_type)
    db.add(job)
    await db.commit()
    kwargs = {
        "job_id": str(job.id),
        "manuscript_id": str(m.id),
        "file_path": m.file_path,
        "provider": None,
        "model": None,
        "owner_id": str(owner.id),
    }
    if job_type == AIJobType.FULL_REVIEW:
        kwargs["guideline_text"] = None
    return kwargs


async def _state(db, kwargs):
    return tuple(
        (
            await db.execute(
                select(AIJob.status, AIJob.error_message, Manuscript.status)
                .join(Manuscript, Manuscript.id == AIJob.manuscript_id)
                .where(AIJob.id == uuid.UUID(kwargs["job_id"]))
            )
        ).one()
    )


def _download_fails(monkeypatch):
    def down(self, key):
        raise ConnectionError("storage is restarting")

    monkeypatch.setattr(StorageService, "download_to_bytes", down)


@pytest.mark.parametrize("name", TASKS)
async def test_only_the_last_attempt_fails_the_job(
    db_session, events, monkeypatch, name
):
    task, job_type, failed = TASKS[name]
    kwargs = await _start(db_session, job_type)
    _download_fails(monkeypatch)

    for retries in (0, 1):
        task.apply(kwargs=kwargs, retries=retries)
        assert await _state(db_session, kwargs) == (
            AIJobStatus.PENDING,
            None,
            ManuscriptStatus.PROCESSING,
        )
        assert failed not in events

    task.apply(kwargs=kwargs, retries=task.max_retries)
    status, error, manuscript = await _state(db_session, kwargs)
    assert (status, error) == (AIJobStatus.FAILED, "storage is restarting")
    # Only a review sets the manuscript's own status
    assert manuscript == (
        ManuscriptStatus.FAILED if name == "review" else ManuscriptStatus.PROCESSING
    )
    assert events.count(failed) == 1


async def test_a_refusal_fails_the_job_at_once(db_session, events, monkeypatch):
    kwargs = await _start(db_session, AIJobType.FULL_REVIEW)
    monkeypatch.setattr(settings, "feature_ai_reviewer", False)
    ai_tasks.run_full_review.apply(kwargs=kwargs)
    assert (await _state(db_session, kwargs))[0] == AIJobStatus.FAILED
    assert events == ["review_failed"]


async def test_a_database_error_doesnt_leave_the_job_running(
    db_session, events, monkeypatch
):
    kwargs = await _start(db_session, AIJobType.FULL_REVIEW)
    monkeypatch.setattr(
        reviews,
        "_store_comments",
        lambda db, *a: db.execute(text("SELECT * FROM no_such_table")),
    )
    ai_tasks.run_full_review.apply(kwargs=kwargs)
    assert (await _state(db_session, kwargs))[0] == AIJobStatus.PENDING
    ai_tasks.run_full_review.apply(
        kwargs=kwargs, retries=ai_tasks.run_full_review.max_retries
    )
    assert (await _state(db_session, kwargs))[0] == AIJobStatus.FAILED


@pytest.mark.parametrize("name", TASKS)
@pytest.mark.parametrize("status", [AIJobStatus.SUCCESS, AIJobStatus.FAILED])
async def test_a_job_sent_twice_runs_once(db_session, events, name, status):
    task, job_type, _ = TASKS[name]
    kwargs = await _start(db_session, job_type)
    job = await db_session.get(AIJob, uuid.UUID(kwargs["job_id"]))
    job.status = status
    await db_session.commit()
    task.apply(kwargs=kwargs)
    assert (await _state(db_session, kwargs))[0] == status
    assert events == []


@pytest.mark.parametrize("answer", ["Sorry, I can't read this.", "[]", '{"title": null}'])
async def test_a_useless_answer_erases_nothing(db_session, events, tmp_path, answer):
    kwargs = await _start(db_session, AIJobType.METADATA_EXTRACT)
    m = await db_session.get(Manuscript, uuid.UUID(kwargs["manuscript_id"]))
    m.title, m.abstract = "My title", "My abstract"
    await db_session.commit()
    record(tmp_path, answer, "metadata.system")

    task = ai_tasks.extract_metadata
    task.apply(kwargs=kwargs, retries=task.max_retries)
    await db_session.refresh(m)
    assert (m.title, m.abstract) == ("My title", "My abstract")
    # Unreadable is a failure; "no title found" is an answer
    readable = answer.startswith("{")
    status, _, _ = await _state(db_session, kwargs)
    assert status == (AIJobStatus.SUCCESS if readable else AIJobStatus.FAILED)


async def test_two_clicks_start_one_review(db_session, events):
    kwargs = await _start(db_session, AIJobType.METADATA_EXTRACT)  # not a review
    mid, owner = (uuid.UUID(kwargs[k]) for k in ("manuscript_id", "owner_id"))
    m = await db_session.get(Manuscript, mid)
    m.status = ManuscriptStatus.UPLOADED
    await db_session.commit()

    async def start(db):
        return await ManuscriptService(db).start_review(
            owner, mid, StartReviewRequest()
        )

    first, second = await crossing(db_session, start, start)
    assert second.detail["title"] == "Review Already Running"
    jobs = await db_session.scalars(
        select(AIJob.id).where(AIJob.job_type == AIJobType.FULL_REVIEW)
    )
    assert [str(i) for i in jobs] == [first["job_id"]]
