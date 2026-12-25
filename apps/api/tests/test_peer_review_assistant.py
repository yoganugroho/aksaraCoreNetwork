"""
The review assistant in the portal (SPEC-peer-review AI; task P7; criteria 9
and 10): started by the reviewer on the round's review copy with audience
REVIEWER and the journal's key; the original refused in double-blind; drafts
on the assignment that the reviewer keeps, edits or discards, which sets the
run's disposition and the review's `assistant_used`; never shown to the
manuscript's owner; not offered when the journal or the instance says no.
Real database (create_all); the fake provider; storage faked.
"""

import json
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.ai_gateway import gateway
from app.ai_gateway.providers.fake import FakeProvider
from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models import (
    AIJob,
    AIJobStatus,
    AIProviderConfig,
    AIRun,
    AIRunStatus,
    AnonStatus,
    Audience,
    Disposition,
    KeySource,
)
from app.models.contributor import Contributor
from app.models.file import File, FileComponent, FileStage
from app.models.journal import BlindMode, Journal
from app.models.manuscript import Manuscript
from app.models.manuscript_section import ManuscriptSection
from app.models.manuscript_version import ManuscriptVersion
from app.models.review import Review
from app.models.review_assignment import ReviewAssignment
from app.models.review_comment import ReviewComment
from app.models.review_round import ReviewerAlias, ReviewRound
from app.models.user import User
from app.services.ai_provider_service import AIProviderService

from .crossing import crossing
from .recorded_answers import record
from .queued_tasks import on_queued

NOW = datetime.now(UTC)
CANARY = "Ada Canary"
ANSWER = json.dumps(
    {
        "summary": "Sound overall.",
        "score": 7,
        "comments": [
            {
                "type": "major",
                "section": "methods",
                "content": "Report the sample size calculation.",
                "evidence_quote": "We study engines.",
                "severity": "high",
            }
        ],
        "recommendation": "minor_revision",
        "recommendation_justification": "Small fixes.",
        "scores": {"overall": 7},
    }
)


@pytest.fixture(autouse=True)
def ai_on(monkeypatch):
    """AI is on here even in `make test-api-ai-off`; the AI-off test turns it off."""
    monkeypatch.setattr(settings, "feature_ai_reviewer", True)


@pytest.fixture
def fake(tmp_path):
    record(tmp_path, ANSWER)
    f = FakeProvider(tmp_path)
    with gateway.fake_provider(f):
        yield f


@pytest.fixture
def no_side_effects(monkeypatch):
    from app.services.storage_service import StorageService
    from app.ai_review import progress, text as ai_review_text

    downloaded = []
    monkeypatch.setattr(StorageService, "__init__", lambda self: None)
    monkeypatch.setattr(
        StorageService,
        "download_to_bytes",
        lambda self, key: downloaded.append(key) or b"%PDF",
    )
    monkeypatch.setattr(
        ai_review_text,
        "extract_text",
        lambda data, name: {
            "abstract": "We study engines.",
            "full_text": "We study engines.",
        },
    )
    monkeypatch.setattr(progress, "publish", lambda *a, **k: None)
    return downloaded


@pytest.fixture
def queued(monkeypatch):
    from app.workers import ai_tasks

    calls = []
    on_queued(monkeypatch, ai_tasks.run_full_review, lambda *a: calls.append(a))
    return calls


class World:
    pass


@pytest.fixture
async def w(db_session):
    """A double-blind round with a confirmed review copy and one accepted
    reviewer; the journal allows the review assistant on the fake provider."""
    w = World()
    w.db = db_session

    def user(name):
        return User(
            email=f"{name}@example.org",
            hashed_password="x",
            full_name=name.title(),
            is_verified=True,
        )

    w.author, w.reviewer, w.other = user("author"), user("reviewer"), user("other")
    w.journal = Journal(
        name="Journal of Ecology",
        short_name="eco",
        primary_language="en",
        blind_mode=BlindMode.DOUBLE_BLIND,
        ai_enabled=True,
        allowed_assistants=["REVIEW_ASSISTANT"],
        allowed_providers=["fake"],
    )
    db_session.add_all([w.author, w.reviewer, w.other, w.journal])
    await db_session.flush()
    w.m = Manuscript(
        owner_id=w.author.id,
        journal_id=w.journal.id,
        editorial_state="UNDER_REVIEW",
        number=7,
        title="On Engines",
        file_path="",
        original_filename="",
    )
    db_session.add(w.m)
    await db_session.flush()
    w.version = ManuscriptVersion(
        manuscript_id=w.m.id,
        number=1,
        submitted_at=NOW,
        snapshot={
            "texts": [
                {
                    "language": "en",
                    "title": "On Engines",
                    "abstract": "We study engines.",
                    "keywords": ["engines"],
                }
            ]
        },
    )
    db_session.add(w.version)
    await db_session.flush()

    def file(stage, name, **kw):
        return File(
            manuscript_id=w.m.id,
            version_id=w.version.id,
            stage=stage,
            storage_key=f"journals/{w.journal.id}/{name}",
            original_filename=name,
            media_type="application/pdf",
            size_bytes=10,
            uploaded_by=w.author.id,
            **kw,
        )

    w.original = file(
        FileStage.SUBMISSION,
        "Ada Canary - paper.pdf",
        component=FileComponent.MANUSCRIPT,
    )
    w.copy = file(
        FileStage.REVIEW_COPY,
        "review-copy.pdf",
        anon_status=AnonStatus.CLEAN,
        confirmed_at=NOW,
    )
    db_session.add_all([w.original, w.copy])
    await db_session.flush()
    w.round = ReviewRound(
        manuscript_id=w.m.id,
        version_id=w.version.id,
        number=1,
        blind_mode="DOUBLE_BLIND",
        review_copy_file_id=w.copy.id,
        started_at=NOW,
    )
    db_session.add(w.round)
    await db_session.flush()
    w.a = ReviewAssignment(
        round_id=w.round.id,
        invited_email="reviewer@example.org",
        invited_name="Rita",
        status="ACCEPTED",
        user_id=w.reviewer.id,
        invited_at=NOW,
        due_at=NOW + timedelta(days=21),
    )
    db_session.add_all(
        [
            w.a,
            ReviewerAlias(manuscript_id=w.m.id, user_id=w.reviewer.id, number=1),
            Contributor(manuscript_id=w.m.id, position=1, display_name=CANARY),
            AIProviderConfig(
                provider="fake",
                encrypted_api_key=AIProviderService().encrypt_key("journal-key"),
                is_active=True,
                journal_id=w.journal.id,
                preferred_model="journal-model",
                is_default=True,
            ),
        ]
    )
    await db_session.commit()
    w.current = w.reviewer
    return w


@pytest.fixture
async def client(w):
    app = create_app()

    async def _db():
        yield w.db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: w.current
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


def _url(w, rest=""):
    return f"/reviews/assignments/{w.a.id}/assistant{rest}"


async def _rows(db, model, *where):
    rows = await db.execute(
        select(model).where(*where).execution_options(populate_existing=True)
    )
    return rows.scalars().all()


async def _job(w):
    job = AIJob(manuscript_id=w.m.id, job_type="FULL_REVIEW", assignment_id=w.a.id)
    w.db.add(job)
    await w.db.commit()
    return job


def _run(w, job, input_file):
    from app.workers.ai_tasks import run_full_review

    return run_full_review(
        job_id=str(job.id),
        manuscript_id=str(w.m.id),
        file_path=input_file.storage_key,
        provider=None,
        model=None,
        guideline_text=None,
        owner_id=str(w.author.id),
        assignment_id=str(w.a.id),
        input_file_id=str(input_file.id),
    )


@pytest.fixture
async def ran(w, fake, no_side_effects):
    """A finished run on the review copy."""
    job = await _job(w)
    _run(w, job, w.copy)
    return job


# ── Starting it ───────────────────────────────────────────────────────────


async def test_the_portal_offers_it_and_starting_queues_the_review_copy(
    w, client, queued
):
    portal = (await client.get(f"/reviews/assignments/{w.a.id}")).json()
    assert portal["assistant_offered"] is True

    r = await client.post(_url(w))
    assert r.status_code == 202, r.text
    assert r.json() == {"offered": True, "status": "PENDING", "comments": []}
    (job,) = await _rows(w.db, AIJob)
    assert job.assignment_id == w.a.id
    assert queued == [
        (
            str(job.id),
            str(w.m.id),
            w.copy.storage_key,
            None,
            None,
            None,
            str(w.author.id),
            str(w.a.id),
            str(w.copy.id),
        None,  # no framework: those are for the owner's own manuscripts
        )
    ]
    # One run at a time
    r = await client.post(_url(w))
    assert r.status_code == 409 and r.json()["detail"]["type"].endswith(
        "/assistant-running"
    )


async def test_an_unconfirmed_review_copy_cant_be_used(w, client, queued):
    w.copy.confirmed_at = None
    await w.db.commit()
    r = await client.post(_url(w))
    assert r.status_code == 409 and r.json()["detail"]["type"].endswith(
        "/no-review-copy"
    )
    assert queued == []


async def test_another_reviewer_gets_404(w, client, queued, ran):
    w.current = w.other
    assert (await client.get(_url(w))).status_code == 404
    assert (await client.post(_url(w))).status_code == 404
    (comment, *_) = await _rows(w.db, ReviewComment)
    r = await client.put(_url(w, f"/comments/{comment.id}"), json={"action": "keep"})
    assert r.status_code == 404
    assert queued == []


# ── The run (criterion 9) ─────────────────────────────────────────────────


async def test_a_double_blind_run_on_the_review_copy_succeeds(w, fake, no_side_effects):
    job = await _job(w)
    result = _run(w, job, w.copy)

    assert result["recommendation"] == "minor_revision"
    assert no_side_effects == [w.copy.storage_key]
    runs = await _rows(w.db, AIRun)
    assert len(runs) == 6  # five specialists and the meta-reviewer
    assert {
        (
            r.status,
            r.assistant,
            r.audience,
            r.requester_id,
            r.journal_id,
            r.version_id,
            r.input_file_id,
            r.key_source,
            r.job_id,
        )
        for r in runs
    } == {
        (
            AIRunStatus.SUCCEEDED,
            "REVIEW_ASSISTANT",
            Audience.REVIEWER,
            w.reviewer.id,
            w.journal.id,
            w.version.id,
            w.copy.id,
            KeySource.JOURNAL,
            job.id,
        )
    }
    comments = await _rows(w.db, ReviewComment)
    assert comments and {c.assignment_id for c in comments} == {w.a.id}
    sections = await _rows(w.db, ManuscriptSection)
    assert sections and {s.file_id for s in sections} == {w.copy.id}
    # A reviewer's drafts never touch the manuscript
    (m,) = await _rows(w.db, Manuscript)
    assert (m.status, m.title) == (w.m.status, "On Engines")


async def test_a_double_blind_run_on_the_original_is_refused(w, fake, no_side_effects):
    job = await _job(w)
    result = _run(w, job, w.original)

    assert "error" in result
    (run,) = await _rows(w.db, AIRun)
    assert (run.status, run.reason, run.audience, run.input_file_id) == (
        AIRunStatus.REFUSED,
        "blinded-input-required",
        Audience.REVIEWER,
        w.original.id,
    )
    assert fake.received == []
    assert no_side_effects == []  # refused before the file was read
    assert await _rows(w.db, ReviewComment) == []
    (job,) = await _rows(w.db, AIJob)
    assert job.status == AIJobStatus.FAILED


# ── Keep, edit, discard ───────────────────────────────────────────────────


async def test_the_reviewer_reads_the_drafts(w, client, ran):
    body = (await client.get(_url(w))).json()
    assert (body["offered"], body["status"]) == (True, "SUCCESS")
    assert body["comments"]
    first = body["comments"][0]
    assert set(first) == {
        "id",
        "agent",
        "kind",
        "section",
        "content",
        "evidence_quote",
        "status",
        "edited_text",
    }
    assert (first["content"], first["status"]) == (
        "Report the sample size calculation.",
        "pending",
    )
    assert CANARY not in str(body)


@pytest.mark.parametrize(
    ("actions", "disposition", "used"),
    [
        (["keep"], Disposition.KEPT, True),
        (["discard"], Disposition.DISCARDED, False),
        (["edit"], Disposition.EDITED, True),
        (["keep", "discard"], Disposition.EDITED, True),
    ],
)
async def test_choices_set_the_disposition_and_assistant_used(
    w, client, ran, actions, disposition, used
):
    comments = (await client.get(_url(w))).json()["comments"]
    for i, c in enumerate(comments):
        action = actions[i % len(actions)]
        if i == len(comments) - 1:
            # Until every comment has a choice, the run stays PENDING
            runs = await _rows(w.db, AIRun)
            assert {r.disposition for r in runs} == {Disposition.PENDING}
        r = await client.put(
            _url(w, f"/comments/{c['id']}"),
            json={"action": action, "text": "Edited." if action == "edit" else None},
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == {"keep": "kept", "edit": "edited"}.get(
            action, "discarded"
        )

    runs = await _rows(w.db, AIRun)
    assert {(r.disposition, r.disposition_by) for r in runs} == {
        (disposition, w.reviewer.id)
    }
    (review,) = await _rows(w.db, Review)
    assert review.assistant_used is used


async def test_discarding_the_last_kept_comment_clears_assistant_used(w, client, ran):
    comments = (await client.get(_url(w))).json()["comments"]
    url = _url(w, f"/comments/{comments[0]['id']}")
    await client.put(url, json={"action": "keep"})
    await client.put(url, json={"action": "discard"})
    (review,) = await _rows(w.db, Review)
    assert review.assistant_used is False


async def test_edit_needs_text(w, client, ran):
    comments = (await client.get(_url(w))).json()["comments"]
    r = await client.put(
        _url(w, f"/comments/{comments[0]['id']}"), json={"action": "edit"}
    )
    assert r.status_code == 422


async def test_a_submitted_review_takes_no_more_choices(w, client, ran):
    comments = (await client.get(_url(w))).json()["comments"]
    w.a.status = "SUBMITTED"
    await w.db.commit()
    r = await client.put(
        _url(w, f"/comments/{comments[0]['id']}"), json={"action": "keep"}
    )
    assert r.status_code == 409
    assert (await client.post(_url(w))).status_code == 409


# ── The owner never sees it ───────────────────────────────────────────────


async def test_the_owner_never_sees_the_reviewers_run(w, client, ran, monkeypatch):
    from app.services.storage_service import StorageService

    monkeypatch.setattr(StorageService, "get_presigned_url", lambda self, *a, **k: "u")
    w.current = w.author
    body = (await client.get(f"/manuscripts/{w.m.id}")).json()
    assert body["ai_jobs"] == []
    r = await client.get(f"/review-actions/comments/{w.m.id}")
    assert (r.status_code, r.json()) == (200, [])
    (comment, *_) = await _rows(w.db, ReviewComment)
    r = await client.patch(
        f"/review-actions/comments/{comment.id}", json={"status": "accepted"}
    )
    assert r.status_code == 404


# ── Policy (criterion 10) ─────────────────────────────────────────────────


async def test_not_offered_when_the_journal_doesnt_allow_it(w, client, queued):
    w.journal.allowed_assistants = []
    await w.db.commit()
    portal = (await client.get(f"/reviews/assignments/{w.a.id}")).json()
    assert portal["assistant_offered"] is False
    assert (await client.get(_url(w))).json()["offered"] is False
    r = await client.post(_url(w))
    assert (r.status_code, r.json()["detail"]["reason"]) == (
        403,
        "assistant-not-allowed",
    )
    assert queued == []
    assert await _rows(w.db, AIJob) == []


async def test_with_ai_off_the_portal_is_the_form_and_the_paper(
    w, client, queued, monkeypatch
):
    monkeypatch.setattr(settings, "feature_ai_reviewer", False)
    url = f"/reviews/assignments/{w.a.id}"
    portal = (await client.get(url)).json()
    assert portal["assistant_offered"] is False
    assert portal["review_copy"] is not None
    r = await client.post(_url(w))
    assert (r.status_code, r.json()["detail"]["reason"]) == (403, "ai-disabled")
    assert queued == []

    r = await client.put(f"{url}/review", json={"recommendation": "ACCEPT"})
    assert r.status_code == 200
    assert (await client.post(f"{url}/submit")).status_code == 200


async def test_two_clicks_start_one_run(w, queued):
    from app.peer_review import assistant

    async def start(db):
        return await assistant.start(db, w.a.id, await db.get(User, w.reviewer.id))

    first, second = await crossing(w.db, start, start)
    assert second.detail["type"].endswith("/assistant-running")
    assert [j.id for j in await _rows(w.db, AIJob)] == [first.id]
    assert len(queued) == 1
