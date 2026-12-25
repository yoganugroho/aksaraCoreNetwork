"""
Metadata suggestions (SPEC-submissions AI section, task S8; criteria 8–9):
parsing the model's answer, starting a run through the gateway, the worker
writing nothing to a journal draft, and the author's review applying only
what was accepted and recording the disposition. Real database (create_all);
the fake provider answers; storage is faked.
"""

import json
import uuid

import fitz
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.ai_gateway import gateway
from app.ai_gateway.providers.fake import FakeProvider
from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models import DomainEvent
from app.models.ai_job import AIJob
from app.models.ai_provider_config import AIProviderConfig
from app.models.ai_run import AIRun, AIRunStatus, Audience, Disposition
from app.models.journal import BlindMode, Journal
from app.models.manuscript import Manuscript
from app.models.user import User
from app.services.ai_provider_service import AIProviderService
from app.services.storage_service import StorageService
from app.submissions.suggestions import parse_suggestions
from app.ai_review import progress
from app.workers import ai_tasks

from .queued_tasks import on_queued


def _pdf() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "A manuscript")
    return doc.tobytes()


PDF = _pdf()

ANSWER = {
    "title": "On the Analytical Engine",
    "abstract": "We describe an engine.",
    "keywords": ["computing", "engines"],
    "contributors": [
        {
            "given_name": "Ada",
            "family_name": "Lovelace",
            "display_name": "Ada Lovelace",
            "email": "ada@example.org",
            "orcid_id": "0000-0002-1825-0097",
            "affiliations": ["Analytical Society, London"],
            "is_corresponding": True,
        },
        {"display_name": "Charles Babbage", "orcid_id": "not-an-id"},
    ],
    "references": ["Menabrea, L. F. (1842). Sketch of the Analytical Engine."],
}


@pytest.fixture(autouse=True)
def _ai_on(monkeypatch):
    monkeypatch.setattr(settings, "feature_ai_reviewer", True)


@pytest.fixture(autouse=True)
def storage(monkeypatch):
    monkeypatch.setattr(StorageService, "__init__", lambda self: None)
    monkeypatch.setattr(StorageService, "upload", lambda self, key, f, ct: key)
    monkeypatch.setattr(StorageService, "download_to_bytes", lambda self, key: PDF)
    monkeypatch.setattr(progress, "publish", lambda *a, **k: None)


@pytest.fixture
def fake(tmp_path):
    (tmp_path / "metadata.system").mkdir()
    (tmp_path / "metadata.system" / "default.txt").write_text(json.dumps(ANSWER))
    f = FakeProvider(tmp_path)
    with gateway.fake_provider(f):
        yield f


@pytest.fixture
def queued(monkeypatch):
    """Capture the task instead of sending it to Celery."""
    calls = []
    on_queued(monkeypatch, ai_tasks.extract_metadata, lambda *a: calls.append(a))
    return calls


class World:
    pass


@pytest.fixture
async def world(db_session):
    w = World()
    w.author = User(
        email="author@example.org",
        hashed_password="x",
        full_name="Author",
        is_verified=True,
    )
    w.journal = Journal(
        name="Journal of Ecology",
        short_name="eco",
        primary_language="en",
        open_for_submissions=True,
        blind_mode=BlindMode.SINGLE_BLIND,
        ai_enabled=True,
        allowed_assistants=["METADATA_EXTRACTION"],
        allowed_providers=["fake"],
    )
    db_session.add_all([w.author, w.journal])
    await db_session.flush()
    db_session.add(
        AIProviderConfig(
            provider="fake",
            journal_id=w.journal.id,
            encrypted_api_key=AIProviderService().encrypt_key("journal-key"),
            preferred_model="journal-model",
            is_active=True,
            is_default=True,
        )
    )
    await db_session.commit()
    w.current = w.author
    return w


@pytest.fixture
async def client(world, db_session):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: world.current
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


async def _draft_with_file(client, world):
    mid = (await client.post(f"/journals/{world.journal.id}/manuscripts")).json()["id"]
    r = await client.post(
        f"/manuscripts/{mid}/files",
        data={"stage": "SUBMISSION", "component": "MANUSCRIPT"},
        files={"file": ("paper.pdf", PDF, "application/pdf")},
    )
    assert r.status_code == 201, r.text
    return mid, r.json()["id"]


async def _extract_and_run(client, world, queued):
    """Start an extraction through the API, then run the queued task here."""
    mid, file_id = await _draft_with_file(client, world)
    r = await client.post(f"/manuscripts/{mid}/extract")
    assert r.status_code == 202, r.text
    assert queued[-1][6] == file_id  # input_file_id
    ai_tasks.extract_metadata(*queued[-1])
    return mid


async def _runs(db_session):
    rows = await db_session.execute(
        select(AIRun)
        .order_by(AIRun.created_at)
        .execution_options(populate_existing=True)
    )
    return list(rows.scalars())


# ── Parsing ───────────────────────────────────────────────────────────────


def test_parse_keeps_valid_values_and_drops_the_rest():
    parsed = parse_suggestions("```json\n" + json.dumps(ANSWER) + "\n```")
    assert parsed["title"] == "On the Analytical Engine"
    ada, charles = parsed["contributors"]
    assert ada["orcid_id"] == "0000-0002-1825-0097" and ada["is_corresponding"]
    assert charles["orcid_id"] is None and charles["display_name"] == "Charles Babbage"


@pytest.mark.parametrize("output", ["not json", "[1, 2]", "", None])
def test_parse_never_fails(output):
    assert parse_suggestions(output) == {
        "title": None,
        "abstract": None,
        "keywords": [],
        "contributors": [],
        "references": [],
    }


def test_parse_drops_invalid_entries_not_the_run():
    parsed = parse_suggestions(
        json.dumps(
            {
                "title": "x" * 600,
                "keywords": ["ok", 3, "", "y" * 101],
                "contributors": [
                    {"email": "no-name@example.org"},
                    "Ada",
                    {"given_name": "Ada"},
                ],
                "references": ["ref", None],
            }
        )
    )
    assert parsed["title"] is None
    assert parsed["keywords"] == ["ok"]
    assert [c["display_name"] for c in parsed["contributors"]] == ["Ada"]
    assert parsed["references"] == ["ref"]


def test_two_corresponding_authors_become_none():
    both = [{"display_name": n, "is_corresponding": True} for n in ("A", "B")]
    parsed = parse_suggestions(json.dumps({"contributors": both}))
    assert [c["is_corresponding"] for c in parsed["contributors"]] == [False, False]


# ── Criterion 8: the run, and nothing written until the author accepts ────


async def test_a_run_writes_nothing_to_the_draft(
    world, client, db_session, fake, queued
):
    mid = await _extract_and_run(client, world, queued)

    [run] = await _runs(db_session)
    assert (run.assistant, run.audience, run.status, run.prompt_template_version) == (
        "METADATA_EXTRACTION",
        Audience.AUTHOR,
        AIRunStatus.SUCCEEDED,
        2,
    )
    assert run.input_file_id is not None and run.version_id is not None

    draft = (await client.get(f"/manuscripts/{mid}/draft")).json()
    assert draft["texts"] == [] and draft["reference_list"] == []
    assert [c["display_name"] for c in draft["contributors"]] == ["Author"]
    m = await db_session.get(Manuscript, uuid.UUID(mid), populate_existing=True)
    assert m.title is None and m.authors is None

    r = await client.get(f"/manuscripts/{mid}/suggestions")
    assert r.status_code == 200
    body = r.json()
    assert body["run_id"] == str(run.id) and body["disposition"] == "PENDING"
    assert [c["display_name"] for c in body["contributors"]] == [
        "Ada Lovelace",
        "Charles Babbage",
    ]


async def test_accepting_everything_applies_it_and_is_kept(
    world, client, db_session, fake, queued
):
    mid = await _extract_and_run(client, world, queued)
    run_id = (await client.get(f"/manuscripts/{mid}/suggestions")).json()["run_id"]
    accept = {"action": "accept"}
    r = await client.post(
        f"/manuscripts/{mid}/suggestions/{run_id}/review",
        json={
            "title": accept,
            "abstract": accept,
            "keywords": accept,
            "contributors": [accept, accept],
            "references": [accept],
        },
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"disposition": "KEPT"}

    draft = (await client.get(f"/manuscripts/{mid}/draft")).json()
    assert draft["texts"][0]["title"] == "On the Analytical Engine"
    assert draft["reference_list"] == ANSWER["references"]
    names = [
        (c["display_name"], c["is_corresponding"], c["orcid_verified"])
        for c in draft["contributors"]
    ]
    # The submitter stays the corresponding author; suggested iDs stay unverified
    assert names == [
        ("Author", True, False),
        ("Ada Lovelace", False, False),
        ("Charles Babbage", False, False),
    ]
    assert draft["contributors"][1]["affiliations"] == [
        {"name": "Analytical Society, London", "ror_id": None}
    ]

    [run] = await _runs(db_session)
    assert (run.disposition, run.disposition_by) == (Disposition.KEPT, world.author.id)
    event = (
        await db_session.execute(
            select(DomainEvent.payload).where(
                DomainEvent.type == "submissions.metadata.suggestion_reviewed"
            )
        )
    ).scalar_one()
    assert event == {"run_id": str(run.id), "kept": 6, "edited": 0, "discarded": 0}

    r = await client.post(f"/manuscripts/{mid}/suggestions/{run_id}/review", json={})
    assert r.status_code == 409


async def test_editing_and_discarding(world, client, db_session, fake, queued):
    mid = await _extract_and_run(client, world, queued)
    run_id = (await client.get(f"/manuscripts/{mid}/suggestions")).json()["run_id"]
    r = await client.post(
        f"/manuscripts/{mid}/suggestions/{run_id}/review",
        json={
            "title": {"action": "edit", "value": "My own title"},
            "contributors": [None, None],
        },
    )
    assert r.json() == {"disposition": "EDITED"}
    draft = (await client.get(f"/manuscripts/{mid}/draft")).json()
    assert draft["texts"][0]["title"] == "My own title"
    assert draft["texts"][0]["abstract"] is None
    assert [c["display_name"] for c in draft["contributors"]] == ["Author"]


async def test_discarding_everything(world, client, db_session, fake, queued):
    mid = await _extract_and_run(client, world, queued)
    run_id = (await client.get(f"/manuscripts/{mid}/suggestions")).json()["run_id"]
    r = await client.post(f"/manuscripts/{mid}/suggestions/{run_id}/review", json={})
    assert r.json() == {"disposition": "DISCARDED"}
    assert (await client.get(f"/manuscripts/{mid}/draft")).json()["texts"] == []


async def test_only_the_submitter_sees_suggestions(
    world, client, db_session, fake, queued
):
    mid = await _extract_and_run(client, world, queued)
    stranger = User(email="s@example.org", hashed_password="x", full_name="S")
    db_session.add(stranger)
    await db_session.commit()
    world.current = stranger
    assert (await client.get(f"/manuscripts/{mid}/suggestions")).status_code == 404
    assert (await client.post(f"/manuscripts/{mid}/extract")).status_code == 404


# ── Criterion 8: refusals at the API ──────────────────────────────────────


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"ai_enabled": False}, "journal-ai-off"),
        ({"allowed_assistants": ["REVIEW_ASSISTANT"]}, "assistant-not-allowed"),
        ({"author_consent_required": True}, "no-author-consent"),
    ],
)
async def test_refused_by_the_policy(world, client, db_session, queued, change, reason):
    for k, value in change.items():
        setattr(world.journal, k, value)
    await db_session.commit()
    mid, _ = await _draft_with_file(client, world)
    r = await client.post(f"/manuscripts/{mid}/extract")
    assert r.status_code == 403, r.text
    assert queued == []
    [run] = await _runs(db_session)
    assert (run.status, run.reason) == (AIRunStatus.REFUSED, reason)
    jobs = await db_session.execute(select(AIJob))
    assert jobs.scalars().all() == []


async def test_consent_given_lets_it_run(world, client, db_session, fake, queued):
    world.journal.author_consent_required = True
    await db_session.commit()
    mid, _ = await _draft_with_file(client, world)
    await client.post(f"/manuscripts/{mid}/consent")
    assert (await client.post(f"/manuscripts/{mid}/extract")).status_code == 202


async def test_needs_the_manuscript_file(world, client):
    mid = (await client.post(f"/journals/{world.journal.id}/manuscripts")).json()["id"]
    r = await client.post(f"/manuscripts/{mid}/extract")
    assert r.status_code == 422
    assert r.json()["detail"]["type"].endswith("/no-manuscript-file")


async def test_ai_off_for_the_instance_is_refused(world, client, monkeypatch, queued):
    monkeypatch.setattr(settings, "feature_ai_reviewer", False)
    mid, _ = await _draft_with_file(client, world)
    assert (await client.post(f"/manuscripts/{mid}/extract")).status_code == 403
    assert queued == []


async def test_a_refused_part_saves_nothing(world, client, db_session, fake, queued):
    """One reference is too long: the title and authors aren't saved either, so
    trying again doesn't add the authors twice."""
    mid = await _extract_and_run(client, world, queued)
    url = f"/manuscripts/{mid}/suggestions"
    run_id = (await client.get(url)).json()["run_id"]
    accept = {"action": "accept"}
    choices = {
        "title": accept,
        "contributors": [accept, accept],
        "references": [{"action": "edit", "value": "x" * 2001}],
    }
    r = await client.post(f"{url}/{run_id}/review", json=choices)
    assert r.status_code == 422, r.text
    await db_session.rollback()  # what the request's session does
    await db_session.refresh(world.author)
    await db_session.refresh(world.journal)

    draft = (await client.get(f"/manuscripts/{mid}/draft")).json()
    assert draft["texts"] == []
    assert [c["display_name"] for c in draft["contributors"]] == ["Author"]

    r = await client.post(
        f"{url}/{run_id}/review", json={**choices, "references": [accept]}
    )
    assert r.status_code == 200, r.text
    draft = (await client.get(f"/manuscripts/{mid}/draft")).json()
    assert [c["display_name"] for c in draft["contributors"]] == [
        "Author",
        "Ada Lovelace",
        "Charles Babbage",
    ]
