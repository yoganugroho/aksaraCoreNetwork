"""
The AI submission check (SPEC-editorial-workflow AI section, task W5;
criteria 7 and 8). Real database (create_all), over HTTP, with a real
submission assigned to a handling editor; the fake provider answers and
storage is faked. The queued task is run here, in the test.
"""

import json
import uuid

import fitz
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.ai_gateway import gateway
from app.ai_gateway.prompts import get_prompt
from app.ai_gateway.providers.fake import FakeProvider
from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.editorial_workflow import submission_check as sc
from app.main import create_app
from app.models.ai_provider_config import AIProviderConfig
from app.models.ai_run import AIRun, AIRunStatus, Audience, Disposition
from app.models.file import File, FileComponent
from app.models.journal import BlindMode, Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.user import User
from app.services.ai_provider_service import AIProviderService
from app.services.storage_service import StorageService
from app.workers import workflow_tasks

from .test_submissions_views import _draft, _submit

from .queued_tasks import on_queued

ANSWER = {
    "flags": [
        {
            "group": "completeness",
            "message": "No data availability statement, which the guidelines ask for.",
            "evidence": None,
        },
        {
            "group": "format",
            "message": "Figure 3 is referred to but not included.",
            "evidence": "as shown in Figure 3",
        },
        {"group": "style", "message": "Not one of the three groups."},
        {"group": "scope", "message": "   "},
    ]
}


def _pdf() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Moss on north faces, as shown in Figure 3.")
    return doc.tobytes()


PDF = _pdf()


@pytest.fixture(autouse=True)
def _ai_on(monkeypatch):
    monkeypatch.setattr(settings, "feature_ai_reviewer", True)


@pytest.fixture(autouse=True)
def storage(monkeypatch):
    def fake_init(self):
        self.bucket = "test"

    monkeypatch.setattr(StorageService, "__init__", fake_init)
    monkeypatch.setattr(StorageService, "upload", lambda self, key, f, ct: key)
    monkeypatch.setattr(StorageService, "download_to_bytes", lambda self, key: PDF)


@pytest.fixture
def fake(tmp_path):
    (tmp_path / sc.TEMPLATE_ID).mkdir()
    (tmp_path / sc.TEMPLATE_ID / "default.txt").write_text(json.dumps(ANSWER))
    f = FakeProvider(tmp_path)
    with gateway.fake_provider(f):
        yield f


@pytest.fixture
def queued(monkeypatch):
    calls = []
    on_queued(
        monkeypatch, workflow_tasks.run_submission_check, lambda *a: calls.append(a)
    )
    return calls


class World:
    pass


@pytest.fixture
async def world(db_session):
    w = World()

    def user(name):
        return User(
            email=f"{name}@example.org",
            hashed_password="x",
            full_name=name.title(),
            is_verified=True,
        )

    for n in ("author", "eic", "manager", "handler", "ae"):
        setattr(w, n, user(n))
    w.journal = Journal(
        name="Journal of Ecology",
        short_name="eco",
        primary_language="en",
        open_for_submissions=True,
        blind_mode=BlindMode.SINGLE_BLIND,
        default_license="CC-BY-4.0",
        allow_suggested_reviewers=True,
        scope="Ecology of plants and soils.",
        author_guidelines="Include a data availability statement.",
        ai_enabled=True,
        allowed_assistants=["SUBMISSION_CHECK"],
        allowed_providers=["fake"],
    )
    db_session.add_all([w.author, w.eic, w.manager, w.handler, w.ae, w.journal])
    await db_session.flush()
    for u, role in [
        (w.eic, RoleEnum.EDITOR_IN_CHIEF),
        (w.manager, RoleEnum.JOURNAL_MANAGER),
        (w.handler, RoleEnum.ASSOCIATE_EDITOR),
        (w.ae, RoleEnum.ASSOCIATE_EDITOR),
    ]:
        db_session.add(
            JournalMembership(user_id=u.id, journal_id=w.journal.id, role=role)
        )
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


@pytest.fixture
async def mid(world, client):
    """Submitted, with `handler` as lead editor: in DESK_REVIEW."""
    world.current = world.author
    mid = await _draft(client, world)
    assert (await _submit(client, mid)).status_code == 200
    world.current = world.eic
    r = await client.post(
        f"/manuscripts/{mid}/editors", json={"user_id": str(world.handler.id)}
    )
    assert r.status_code == 201, r.text
    world.current = world.handler
    return mid


async def _runs(db):
    found = await db.execute(
        select(AIRun)
        .where(AIRun.assistant == sc.ASSISTANT)
        .order_by(AIRun.created_at)
        .execution_options(populate_existing=True)
    )
    return list(found.scalars())


async def _state(db, mid):
    m = await db.get(Manuscript, uuid.UUID(mid))
    await db.refresh(m)
    return m.editorial_state


async def _check(client, mid, queued):
    """Start a check over HTTP, then run the queued task here."""
    r = await client.post(f"/manuscripts/{mid}/submission-check")
    assert r.status_code == 202, r.text
    workflow_tasks.run_submission_check(*queued[-1])


# ── Pure parts ──────────────────────────────────────────────────────────────


def test_parse_keeps_valid_flags_and_drops_the_rest():
    flags = sc.parse_flags("```json\n" + json.dumps(ANSWER) + "\n```")
    assert [f["group"] for f in flags] == ["completeness", "format"]
    assert flags[1]["evidence"] == "as shown in Figure 3"
    long = {"flags": [{"group": "scope", "message": "x" * 900, "evidence": 5}]}
    (only,) = sc.parse_flags(json.dumps(long))
    assert len(only["message"]) == sc.MESSAGE_MAX and only["evidence"] is None


@pytest.mark.parametrize("output", ["not json", "[]", '{"flags": "x"}', "", None])
def test_parse_never_fails(output):
    assert sc.parse_flags(output) == []


def test_the_prompt_carries_scope_guidelines_and_word_count():
    prompt = sc.build_prompt(
        "Three short words", scope="Ecology.", author_guidelines=None
    )
    assert "Journal scope:\nEcology." in prompt
    assert "Author guidelines:\n(The journal gives none.)" in prompt
    assert "Word count (counted by the system): 3" in prompt


@pytest.mark.parametrize(
    "choices, expected",
    [
        (["keep", "keep"], Disposition.KEPT),
        (["discard", "discard"], Disposition.DISCARDED),
        (["keep", "discard"], Disposition.EDITED),
        ([], Disposition.KEPT),
    ],
)
def test_disposition_follows_the_choices(choices, expected):
    assert sc.disposition_of(choices) == expected


def test_the_template_is_released():
    assert get_prompt(sc.TEMPLATE_ID).version == 1


# ── A run (criterion 7) ────────────────────────────────────────────────────


async def test_a_check_writes_one_staff_row_and_changes_nothing(
    client, world, mid, db_session, fake, queued
):
    before = await _state(db_session, mid)
    await _check(client, mid, queued)

    (run,) = await _runs(db_session)
    assert run.status == AIRunStatus.SUCCEEDED
    assert run.audience == Audience.STAFF
    assert run.requester_id == world.handler.id
    assert run.prompt_template_id == sc.TEMPLATE_ID and run.prompt_template_version == 1
    file = await db_session.get(File, run.input_file_id)
    assert file.component == FileComponent.MANUSCRIPT
    assert file.version_id == run.version_id
    (sent,) = fake.received
    assert "Ecology of plants and soils." in sent.prompt
    assert "Figure 3" in sent.prompt

    view = (await client.get(f"/manuscripts/{mid}/submission-check")).json()
    assert view["status"] == "SUCCEEDED" and view["disposition"] == "PENDING"
    assert [f["group"] for f in view["flags"]] == ["completeness", "format"]
    assert view["choices"] is None
    assert await _state(db_session, mid) == before == "DESK_REVIEW"


async def test_review_keeps_or_discards_each_flag(
    client, world, mid, db_session, fake, queued
):
    await _check(client, mid, queued)
    run_id = (await client.get(f"/manuscripts/{mid}/submission-check")).json()["run_id"]
    url = f"/manuscripts/{mid}/submission-check/{run_id}/review"
    assert (await client.post(url, json={"choices": ["keep"]})).status_code == 422

    r = await client.post(url, json={"choices": ["keep", "discard"]})
    assert r.status_code == 200, r.text
    assert r.json()["disposition"] == "EDITED"
    view = (await client.get(f"/manuscripts/{mid}/submission-check")).json()
    assert view["choices"] == ["keep", "discard"]
    assert view["disposition"] == "EDITED"
    (run,) = await _runs(db_session)
    assert run.disposition == Disposition.EDITED
    assert run.disposition_by == world.handler.id

    again = await client.post(url, json={"choices": ["keep", "keep"]})
    assert again.status_code == 409
    assert await _state(db_session, mid) == "DESK_REVIEW"


async def test_a_check_sent_twice_runs_once(
    client, world, mid, db_session, fake, queued
):
    await _check(client, mid, queued)
    workflow_tasks.run_submission_check(*queued[-1])
    assert len(await _runs(db_session)) == 1
    await _check(client, mid, queued)  # asked for again: a new run
    assert len(await _runs(db_session)) == 2


async def test_flags_are_for_the_handler_and_eic_only(client, world, mid, fake, queued):
    await _check(client, mid, queued)
    url = f"/manuscripts/{mid}/submission-check"
    world.current = world.eic
    assert (await client.get(url)).status_code == 200
    world.current = world.manager  # sees the manuscript, doesn't handle it
    assert (await client.get(url)).status_code == 403
    world.current = world.ae  # not assigned: doesn't see it
    assert (await client.get(url)).status_code == 404
    world.current = world.author
    assert (await client.get(url)).status_code == 404
    assert (await client.post(url)).status_code == 404

    # The author's ledger says a check ran, never what it found.
    ledger = await client.get(f"/manuscripts/{mid}/ai-runs")
    assert "Figure 3" not in ledger.text


async def test_no_check_yet_is_null(client, mid):
    r = await client.get(f"/manuscripts/{mid}/submission-check")
    assert r.status_code == 200 and r.json() is None


# ── Refusals (criterion 7) and AI off (criterion 8) ────────────────────────


async def test_refused_when_the_journal_doesnt_allow_it(
    client, world, mid, db_session, queued
):
    world.journal.allowed_assistants = ["METADATA_EXTRACTION"]
    await db_session.commit()
    r = await client.post(f"/manuscripts/{mid}/submission-check")
    assert r.status_code == 403
    assert r.json()["detail"]["reason"] == "assistant-not-allowed"
    assert queued == []
    (run,) = await _runs(db_session)
    assert run.status == AIRunStatus.REFUSED and run.audience == Audience.STAFF


async def test_refused_without_the_authors_consent(
    client, world, mid, db_session, queued
):
    world.journal.author_consent_required = True  # turned on after submission
    await db_session.commit()
    r = await client.post(f"/manuscripts/{mid}/submission-check")
    assert r.status_code == 403
    assert r.json()["detail"]["reason"] == "no-author-consent"
    assert queued == []


async def test_with_ai_off_desk_review_works_without_flags(
    client, world, mid, monkeypatch, queued
):
    monkeypatch.setattr(settings, "feature_ai_reviewer", False)
    r = await client.post(f"/manuscripts/{mid}/submission-check")
    assert r.status_code == 403
    assert r.json()["detail"]["reason"] == "ai-disabled"
    assert queued == []
    page = await client.get(f"/manuscripts/{mid}/desk")
    assert page.status_code == 200, page.text
    assert page.json()["actions"] == ["desk_reject", "return", "send_to_review"]
    r = await client.post(
        f"/manuscripts/{mid}/desk/return",
        json={
            "template_id": "return-fixes",
            "body": "Fix it.",
            "reasons": ["formatting"],
        },
    )
    assert r.status_code == 200, r.text


async def test_the_desk_page_shows_the_latest_check(client, mid, fake, queued):
    await _check(client, mid, queued)
    page = (await client.get(f"/manuscripts/{mid}/desk")).json()
    check = page["submission_check"]
    assert check["status"] == "SUCCEEDED"
    assert [f["group"] for f in check["flags"]] == ["completeness", "format"]
