"""
The M1 run (product.md milestone M1; SPEC-decisions criterion 8; task D8),
over HTTP from a fresh journal to a resubmitted revision:

1. a super admin creates a journal with its manager, and the manager sets it
   up: double-blind, open for submissions, its staff and its AI policy
2. an author whose account is linked to an ORCID iD submits; the iD is
   verified on their contributor row
3. the editor-in-chief assigns the handling editor, who desk-reviews it and
   invites two reviewers by email
4. one reviewer registers from the invitation and reviews double-blind
5. the editor closes the round and sends a major-revision decision
6. the author resubmits with a response to reviewers

It runs three times:

- ai_on: every assistant along the way runs on the fake provider:
  metadata extraction, the submission check, the review assistant and the
  decision-letter draft
- ai_off: the instance has AI off (FEATURE_AI_REVIEWER); every AI entry
  point is refused or hidden, and the run passes on templates
- local_only: the journal allows local models only; the fake local provider
  answers

Each time every call that reached a provider has a ledger row (and every
refused attempt one too), and every response, file and notification an
invitee or reviewer gets is free of the author's identity: the anonymity
suite's canaries and driver. The author, whose name, email, ORCID iD and
affiliation are those canaries, also hid them in the blinded file's metadata.

The fake provider can't be saved through the API (by design), so the
journal's key is written directly. Users exist already (registration is
covered elsewhere); the ORCID link is set on the account as ORCID sign-in
would. Celery tasks are captured and run here; storage is a dict.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.ai_gateway import gateway
from app.ai_gateway.providers.fake import FakeProvider
from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models.ai_provider_config import AIProviderConfig
from app.models.ai_run import AIRun, AIRunStatus, Audience, Disposition, KeySource
from app.models.contributor import Contributor
from app.models.file import AnonStatus, File
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.user import User
from app.services.ai_provider_service import AIProviderService
from app.ai_review import progress
from app.workers import ai_tasks, workflow_tasks

from .. import test_peer_review_assistant as assistant_test
from .. import test_submission_check as check_test
from .. import test_submissions_extraction as extraction_test
from ..anonymity import test_double_blind as anon
from ..queued_tasks import on_queued
from ..recorded_answers import AGENT_TEMPLATES

# The anonymity suite's fakes: storage as a dict, the files queue, tokens
store, queue, tokens = anon.store, anon.queue, anon.tokens

MODES = ("ai_on", "ai_off", "local_only")
ASSISTANTS = [
    "METADATA_EXTRACTION",
    "SUBMISSION_CHECK",
    "REVIEW_ASSISTANT",
    "DECISION_LETTER_DRAFT",
]
LETTER = (
    "Dear {{ author_name }},\n\n"
    "Thank you for submitting {{ number }}, “{{ title }}”, to {{ journal_name }}."
    " Reviewer 1 asks for more detail in the methods.\n\n"
    "{{ reviews_block }}\n\n"
    "Please submit your revised manuscript by {{ due_date }}.\n\n"
    "Yours sincerely,\n{{ editor_name }}"
)
# Recorded answers, one per prompt template the run uses
ANSWERS = {
    "metadata.system": json.dumps(extraction_test.ANSWER),
    "submission_check.system": json.dumps(check_test.ANSWER),
    **dict.fromkeys(AGENT_TEMPLATES, assistant_test.ANSWER),
    "decision_letter_draft.system": LETTER,
}


# ── Fakes for the AI path ─────────────────────────────────────────────────


@pytest.fixture
def fake(tmp_path, monkeypatch):
    for template_id, answer in ANSWERS.items():
        (tmp_path / template_id).mkdir()
        (tmp_path / template_id / "default.txt").write_text(answer)
    monkeypatch.setattr(progress, "publish", lambda *a, **k: None)
    f = FakeProvider(tmp_path)
    with gateway.fake_provider(f):
        yield f


@pytest.fixture
def tasks(monkeypatch):
    """The AI tasks the routes queue, captured to run here."""
    queued: dict[str, list] = {}
    for name, task in (
        ("extract", ai_tasks.extract_metadata),
        ("check", workflow_tasks.run_submission_check),
        ("review", ai_tasks.run_full_review),
    ):
        queued[name] = []
        on_queued(monkeypatch, task, lambda *a, _n=name: queued[_n].append(a))
    return queued


def _run(task, queued: list) -> None:
    task(*queued.pop())


# ── The people (accounts exist; registration is covered elsewhere) ────────


@dataclass
class World:
    db: object
    current: User | None = None
    users: dict[str, User] = field(default_factory=dict)

    def __getattr__(self, name):
        try:
            return self.__dict__["users"][name]
        except KeyError:
            raise AttributeError(name) from None


@pytest.fixture
async def world(db_session):
    w = World(db=db_session)

    def user(key, email, name):
        u = User(email=email, hashed_password="x", full_name=name, is_verified=True)
        w.users[key] = u
        return u

    user("admin", "admin@example.org", "Ann Admin")
    user("manager", "manager@example.org", "Max Manager")
    user("eic", "eic@example.org", "Eve Chief")
    user("editor", "editor@example.org", "Edith Editor")
    author = user("author", anon.AUTHOR_EMAIL, anon.AUTHOR_NAME)
    author.affiliation = anon.AUTHOR_AFFILIATION
    author.orcid_id = anon.AUTHOR_ORCID  # linked by ORCID sign-in
    db_session.add_all(w.users.values())
    await db_session.flush()
    db_session.add(
        JournalMembership(
            user_id=w.admin.id, journal_id=None, role=RoleEnum.SUPER_ADMIN
        )
    )
    await db_session.commit()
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


async def _ok(r, status=200):
    assert r.status_code == status, (r.request.method, r.request.url, r.text)
    return r.json() if r.content else None


def _refused(r) -> None:
    assert r.status_code == 403, (r.request.url, r.text)
    assert r.json()["detail"]["reason"] == "ai-disabled", r.text


async def _upload(client, mid, component, data, filename):
    await _ok(
        await client.post(
            f"/manuscripts/{mid}/files",
            data={"stage": "SUBMISSION", "component": component},
            files={"file": (filename, data, "application/pdf")},
        ),
        201,
    )


async def _upload_parts(client, mid, text):
    """The manuscript, the blinded manuscript (with the author hidden in its
    metadata and name, for the review copy to strip) and the title page."""
    name = anon.AUTHOR_NAME
    await _upload(
        client, mid, "MANUSCRIPT", anon._pdf(f"By {name}. {text}"), f"{name}.pdf"
    )
    await _upload(
        client,
        mid,
        "BLINDED_MANUSCRIPT",
        anon._pdf(text, who=name),
        f"{name} - blinded.pdf",
    )
    await _upload(client, mid, "TITLE_PAGE", anon._pdf(f"{name}"), "title.pdf")


# ── The run ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("mode", MODES)
async def test_m1_run(
    mode, world, client, store, queue, tokens, fake, tasks, monkeypatch
):
    ai = mode != "ai_off"
    monkeypatch.setattr(settings, "feature_ai_reviewer", ai)
    monkeypatch.setattr(settings, "feature_local_llm", mode == "local_only")
    db = world.db

    # 1. The journal: created with its manager, then set up by them
    world.current = world.admin
    journal = await _ok(
        await client.post(
            "/journals",
            json={"name": "Journal of Ecology", "manager_email": world.manager.email},
        ),
        201,
    )
    jid = journal["id"]
    world.current = world.manager
    await _ok(
        await client.patch(
            f"/journals/{jid}/settings",
            json={
                "short_name": "eco",
                "publisher": "Ecology Society",
                "contact_email": "office@example.org",
                "primary_language": "en",
                "default_license": "CC-BY-4.0",
                "blind_mode": "DOUBLE_BLIND",
                "review_days": 21,
                "open_for_submissions": True,
                "ai_enabled": True,
                "allowed_assistants": ASSISTANTS,
                **(
                    {"ai_local_only": True}
                    if mode == "local_only"
                    else {"allowed_providers": ["openai"]}
                ),
            },
        )
    )
    for u, role in ((world.eic, "EDITOR_IN_CHIEF"), (world.editor, "ASSOCIATE_EDITOR")):
        await _ok(
            await client.post(
                f"/journals/{jid}/members", json={"email": u.email, "role": role}
            ),
            201,
        )
    # The journal's key, on the fake provider (which the API won't save)
    j = await db.get(Journal, jid)
    if mode != "local_only":
        j.allowed_providers = ["fake"]
    db.add(
        AIProviderConfig(
            provider="fake-local" if mode == "local_only" else "fake",
            journal_id=j.id,
            encrypted_api_key=AIProviderService().encrypt_key("journal-key"),
            preferred_model="journal-model",
            is_active=True,
            is_default=True,
        )
    )
    await db.commit()

    # 2. The author submits; their ORCID-linked account verifies the iD
    world.current = world.author
    mid = (await _ok(await client.post(f"/journals/{jid}/manuscripts"), 201))["id"]
    await _upload_parts(client, mid, "Methods and results.")
    r = await client.post(f"/manuscripts/{mid}/extract")
    if ai:
        await _ok(r, 202)
        _run(ai_tasks.extract_metadata, tasks["extract"])
    else:
        _refused(r)
    await _ok(
        await client.put(
            f"/manuscripts/{mid}/texts/en",
            json={"title": "On Engines", "abstract": "We study engines."},
        )
    )
    await _ok(
        await client.put(
            f"/manuscripts/{mid}/declarations",
            json={
                "declarations": {"ai_use": {"used": False}, "conflicts": {"none": True}}
            },
        )
    )
    submitted = await _ok(
        await client.post(f"/manuscripts/{mid}/submit", json={"license_agreed": True})
    )
    assert submitted["version_number"] == 1
    [contributor] = (
        (await db.execute(select(Contributor).where(Contributor.manuscript_id == mid)))
        .scalars()
        .all()
    )
    assert (contributor.orcid_id, contributor.orcid_verified) == (
        anon.AUTHOR_ORCID,
        True,
    )

    # 3. The EIC assigns the handling editor, who desk-reviews and sends it
    #    to review; the copy is stripped and released; two invitations by email
    world.current = world.eic
    await _ok(
        await client.post(
            f"/manuscripts/{mid}/editors", json={"user_id": str(world.editor.id)}
        ),
        201,
    )
    world.current = world.editor
    r = await client.post(f"/manuscripts/{mid}/submission-check")
    if ai:
        await _ok(r, 202)
        _run(workflow_tasks.run_submission_check, tasks["check"])
        check = await _ok(await client.get(f"/manuscripts/{mid}/submission-check"))
        assert check["status"] == "SUCCEEDED" and check["flags"]
    else:
        _refused(r)
    rnd = await _ok(await client.post(f"/manuscripts/{mid}/rounds"), 201)
    await anon._run_jobs(world, queue)
    copy = await db.get(File, rnd["review_copy_file_id"])
    await db.refresh(copy)
    assert copy.anon_status == AnonStatus.CLEAN, copy.anon_report
    await _ok(await client.post(f"/files/{copy.id}/confirm-review-copy", json={}))
    for email, name in (
        (anon.REVIEWER_EMAIL, anon.REVIEWER_NAME),
        ("second@example.org", "Sam Second"),
    ):
        await _ok(
            await client.post(
                f"/manuscripts/{mid}/rounds/1/invitations",
                json={"email": email, "name": name, "message": "Please review."},
            ),
            201,
        )

    # 4. The reviewer, double-blind: every response and file they get is
    #    checked for the author's identity by the driver
    d = anon.Driver(client, world)
    world.current = None
    token = tokens[anon.REVIEWER_EMAIL]
    peek = (
        await d.call("POST", "/review-invitations/peek", json={"token": token})
    ).json()
    assert peek["title"] == "On Engines"
    await d.call(
        "POST",
        "/review-invitations/register",
        json={
            "token": token,
            "full_name": anon.REVIEWER_NAME,
            "password": "Str0ng-enough!",
            "affiliation": "Canaryreviewer Lab",
        },
        expect=201,
    )
    reviewer = await anon._user(db, anon.REVIEWER_EMAIL)
    world.current = reviewer
    [row] = (await d.call("GET", "/reviews/assignments")).json()
    one = {"assignment_id": row["id"]}
    portal = (await d.call("GET", "/reviews/assignments/{assignment_id}", one)).json()
    assert portal["review_copy"]["id"] == str(copy.id)
    for f in (
        await db.execute(select(File).where(File.manuscript_id == mid))
    ).scalars():
        await d.download(f.id, expect=200 if f.id == copy.id else 404)

    start = "/reviews/assignments/{assignment_id}/assistant"
    if ai:
        await d.call("POST", start, one, expect=202)
        _run(ai_tasks.run_full_review, tasks["review"])
        view = (await d.call("GET", start, one)).json()
        assert view["status"] == "SUCCESS" and view["comments"], view
        for c in view["comments"]:
            await d.call(
                "PUT",
                start + "/comments/{comment_id}",
                {**one, "comment_id": c["id"]},
                json={"action": "keep"},
            )
    else:
        assert (await d.call("GET", start, one)).json()["offered"] is False
        _refused(await d.call("POST", start, one, expect=403))
    await d.call(
        "PUT",
        "/reviews/assignments/{assignment_id}/review",
        one,
        json={
            "recommendation": "MAJOR_REVISION",
            "comments_to_author": "The methods need more detail.",
            "confidential_comments": anon.CONFIDENTIAL,
            "answers": {"originality": 4},
        },
    )
    await d.call("POST", "/reviews/assignments/{assignment_id}/submit", one)
    await d.call("GET", "/notifications")

    # 5. The editor closes the round and sends a major revision
    world.current = world.editor
    await _ok(await client.post(f"/manuscripts/{mid}/rounds/1/close", json={}))
    context = await _ok(await client.get(f"/manuscripts/{mid}/decision-context"))
    assert context["ai_draft_offered"] is ai
    draft = await _ok(
        await client.post(
            f"/manuscripts/{mid}/decisions", json={"type": "MAJOR_REVISION"}
        ),
        201,
    )
    url = f"/manuscripts/{mid}/decisions/{draft['id']}"
    r = await client.post(f"{url}/ai-draft")
    if ai:
        letter = (await _ok(r))["letter_text"]
        assert "Reviewer 1:\nThe methods need more detail." in letter
        # The editor edits the AI draft before sending it
        await _ok(
            await client.put(url, json={"letter_text": letter + "\n\nWith thanks."})
        )
    else:
        _refused(r)
    sent = await _ok(await client.post(f"{url}/send"))
    assert sent["status"] == "SENT"
    m = await db.get(Manuscript, mid)
    await db.refresh(m)
    assert m.editorial_state == "REVISION_REQUESTED"

    # 6. The author reads the letter and resubmits with a response
    world.current = world.author
    [decision] = await _ok(await client.get(f"/manuscripts/{mid}/decisions"))
    assert decision["reviews"] == [
        {"alias": "Reviewer 1", "comments_to_author": "The methods need more detail."}
    ]
    anon.assert_clean(
        "the author's decision", json.dumps(decision), anon.REVIEWER_CANARIES
    )
    assert (await _ok(await client.get(f"/manuscripts/{mid}/draft")))[
        "version_number"
    ] == 2
    await _upload_parts(client, mid, "Methods, in more detail.")
    await _ok(
        await client.put(
            f"/manuscripts/{mid}/declarations",
            json={
                "declarations": {"ai_use": {"used": False}, "conflicts": {"none": True}}
            },
        )
    )
    await _ok(
        await client.put(
            f"/manuscripts/{mid}/response-to-reviewers",
            json={"response_to_reviewers": "We added the methods detail."},
        )
    )
    again = await _ok(
        await client.post(f"/manuscripts/{mid}/submit", json={"license_agreed": True})
    )
    assert (again["version_number"], again["editorial_state"]) == (2, "DESK_REVIEW")

    # The ledger: every provider call has a row, every refusal too
    runs = list(
        (
            await db.execute(
                select(AIRun)
                .order_by(AIRun.created_at)
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    assert all(str(r.journal_id) == jid for r in runs)
    calls = len(fake.received) + len(fake.embedded)
    succeeded = [r for r in runs if r.status == AIRunStatus.SUCCEEDED]
    assert len(succeeded) == calls
    if not ai:
        assert calls == 0
        assert {(r.status, r.reason) for r in runs} == {
            (AIRunStatus.REFUSED, "ai-disabled")
        }
        assert {r.assistant for r in runs} == set(ASSISTANTS)
        return
    assert [r for r in runs if r.status != AIRunStatus.SUCCEEDED] == []
    assert set(ASSISTANTS) <= {r.assistant for r in runs}
    provider = "fake-local" if mode == "local_only" else "fake"
    assert {(r.provider, r.key_source) for r in runs} == {(provider, KeySource.JOURNAL)}
    if mode == "local_only":
        assert all(r.cost_usd == 0 for r in runs)
    by = {r.assistant: r for r in runs}
    assert by["REVIEW_ASSISTANT"].audience == Audience.REVIEWER
    assert by["REVIEW_ASSISTANT"].input_file_id == copy.id
    letter_run = by["DECISION_LETTER_DRAFT"]
    assert letter_run.audience == Audience.STAFF
    assert letter_run.input_review_ids == draft["included_review_ids"]
    assert letter_run.disposition == Disposition.EDITED  # recorded at send
