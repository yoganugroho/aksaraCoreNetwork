"""
The anonymity suite (SPEC-peer-review R6, success criterion 1; task P6;
domain model "How it is tested").

One double-blind round on a canary manuscript: its contributor has a unique
name, email, ORCID iD and affiliation, and the blinded file carries them in
its PDF metadata, XMP, an annotation, an embedded file and its file name.
The reviewer has a canary of their own.

- Forward: every route in app/peer_review/registry.py is called as the
  invitee or reviewer, every file the reviewer reaches is downloaded and its
  bytes read, every reviewer-facing notification is rendered from what the
  code actually sent, and the reviewer's timeline is read. No author canary
  may appear, and every registered route and notification type must have
  been exercised.
- Reverse: every author view and every file the author reaches, after the
  editor sends a revision decision that includes the review, has no reviewer
  canary and no confidential comment; nor has the decision letter.

The review assistant (P7) is in it too: the reviewer runs it on the review
copy through the fake provider, whose recorded requests must carry no author
canary, and its drafts are read and kept through the portal routes.

Real database (create_all) and the real strip/scan task; storage is a dict.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import fitz
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.ai_gateway import gateway
from app.ai_gateway.providers.fake import FakeProvider
from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.decisions import service as decision_service
from app.events.read import ReviewerView, read_timeline
from app.main import create_app
from app.models.ai_provider_config import AIProviderConfig
from app.models.contributor import Contributor, ContributorAffiliation
from app.models.editor_assignment import EditorAssignment
from app.models.file import AnonStatus, File, FileComponent, FileStage
from app.models.journal import BlindMode, Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.manuscript_text import ManuscriptText
from app.models.manuscript_version import ManuscriptVersion
from app.models.review_assignment import ReviewAssignment
from app.models.review_round import ReviewRound
from app.models.reviewer_suggestion import ReviewerSuggestion
from app.models.user import User
from app.notifications.types import NotificationType, render
from app.peer_review import invitations, registry, reminders, reviews, rounds
from app.peer_review.reminders import send_reminders
from app.services.ai_provider_service import AIProviderService
from app.services.storage_service import StorageService
from app.workers import ai_tasks, file_tasks

NOW = datetime.now(UTC)
DAY = timedelta(days=1)

# ── Canaries ──────────────────────────────────────────────────────────────
# Matched case-insensitively against everything a viewer gets.

AUTHOR_NAME = "Ada Canaryauthor"
AUTHOR_EMAIL = "ada@canaryauthor.example.org"
AUTHOR_ORCID = "0000-0002-9079-593X"
AUTHOR_AFFILIATION = "Canaryauthor Institute"
AUTHOR_CANARIES = ("canaryauthor", AUTHOR_ORCID.lower(), "00000002907959")

REVIEWER_NAME = "Grace Canaryreviewer"
REVIEWER_EMAIL = "grace@canaryreviewer.example.org"
CONFIDENTIAL = "Confidential note canaryconfidential"
REVIEWER_CANARIES = ("canaryreviewer", "canaryconfidential")


def _leaks(text: str, canaries: tuple[str, ...]) -> list[str]:
    low = text.lower()
    return [c for c in canaries if c in low]


def assert_clean(where: str, text: str, canaries: tuple[str, ...]) -> None:
    assert not _leaks(text, canaries), f"{where} leaks {_leaks(text, canaries)}"


def _pdf(text: str, *, who: str | None = None) -> bytes:
    """A PDF with `text` on its page; with `who`, that name hidden in every
    place `files` strips: Info, XMP, an annotation and an embedded file."""
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    if who:
        doc.set_metadata(
            {
                "author": who,
                "creator": who,
                "producer": who,
                "title": who,
                "subject": who,
                "keywords": who,
            }
        )
        doc.set_xml_metadata(
            f'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
            f'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            f"<rdf:Description><dc:creator>{who}</dc:creator></rdf:Description>"
            f"</rdf:RDF></x:xmpmeta>"
        )
        note = page.add_text_annot((72, 120), "See here")
        note.set_info(title=who)
        note.update()
        doc.embfile_add(f"{who}.txt", who.encode(), filename=f"{who}.txt")
    return doc.tobytes()


def pdf_texts(data: bytes) -> str:
    """Everything readable in a PDF: decompressed bytes, page text, Info,
    XMP, annotation authors and embedded file names."""
    doc = fitz.open(stream=data, filetype="pdf")
    parts = [doc.tobytes(expand=255).decode("latin-1"), str(doc.metadata)]
    parts.append(doc.get_xml_metadata() or "")
    parts += [doc.embfile_info(i)["name"] for i in range(doc.embfile_count())]
    for page in doc:
        parts.append(page.get_text())
        parts += [str(a.info) for a in page.annots()]
    return "\n".join(parts)


# ── Fakes: storage, the files queue, notify ───────────────────────────────


@pytest.fixture
def store(monkeypatch):
    objects: dict[str, bytes] = {}

    def upload(self, key, file_obj, content_type):
        objects[key] = file_obj.read()
        return key

    monkeypatch.setattr(StorageService, "__init__", lambda self: None)
    monkeypatch.setattr(StorageService, "upload", upload)
    monkeypatch.setattr(StorageService, "download_to_bytes", lambda s, k: objects[k])
    monkeypatch.setattr(
        StorageService, "get_presigned_url", lambda s, k, *a, **kw: f"https://s3/{k}"
    )
    monkeypatch.setattr(
        StorageService,
        "open_object",
        lambda s, k: (iter([objects[k]]), len(objects[k])),
    )
    return objects


@pytest.fixture
def queue(monkeypatch):
    """The review-copy task is queued here and run by run_jobs()."""
    calls: list[list] = []
    monkeypatch.setattr(
        file_tasks.process_review_copy,
        "apply_async",
        lambda args=None, **kw: calls.append(args),
    )
    return calls


@pytest.fixture
def assistant(monkeypatch, tmp_path):
    """The review assistant on the fake provider; a started run is queued
    here and run by _run_assistant()."""
    monkeypatch.setattr(settings, "feature_ai_reviewer", True)
    monkeypatch.setattr(ai_tasks, "_publish_event", lambda *a, **k: None)
    calls: list[tuple] = []
    monkeypatch.setattr(
        ai_tasks.run_full_review, "delay", lambda *a, **k: calls.append(a)
    )
    (tmp_path / "review.system").mkdir()
    (tmp_path / "review.system" / "default.txt").write_text(ASSISTANT_ANSWER)
    fake = FakeProvider(tmp_path)
    with gateway.fake_provider(fake):
        yield fake, calls


ASSISTANT_ANSWER = json.dumps(
    {
        "summary": "Sound overall.",
        "score": 7,
        "comments": [
            {
                "type": "major",
                "section": "methods",
                "content": "Report the sample size calculation.",
                "evidence_quote": "Methods and results.",
                "severity": "high",
            }
        ],
        "recommendation": "minor_revision",
        "recommendation_justification": "Small fixes.",
        "scores": {"overall": 7},
    }
)


@dataclass
class Sent:
    type: NotificationType
    email: str
    context: dict


@pytest.fixture
def sent(monkeypatch):
    """Every notify() call of peer-review and decisions, with the context the
    code built."""
    out: list[Sent] = []
    for module in (invitations, reminders, rounds, reviews, decision_service):
        original = module.notify

        async def wrapper(db, *, _original=original, **kw):
            r = kw["recipient"]
            email = r if isinstance(r, str) else r.email
            out.append(Sent(kw["type"], email.lower(), dict(kw["context"])))
            return await _original(db, **kw)

        monkeypatch.setattr(module, "notify", wrapper)
    return out


@pytest.fixture
def tokens(monkeypatch):
    issued: dict[str, str] = {}
    for module in (invitations, reminders):
        original = module.issue_action_token

        def capture(db, *, _original=original, **kw):
            issued[kw["email"].lower()] = _original(db, **kw)
            return issued[kw["email"].lower()]

        monkeypatch.setattr(module, "issue_action_token", capture)
    return issued


# ── The canary manuscript ─────────────────────────────────────────────────


class World:
    current: User | None = None


@pytest.fixture
async def world(db_session, store):
    w = World()
    w.db = db_session

    def user(email, name):
        return User(email=email, hashed_password="x", full_name=name, is_verified=True)

    w.author = user(AUTHOR_EMAIL, AUTHOR_NAME)
    w.author.affiliation = AUTHOR_AFFILIATION
    w.author.orcid_id = AUTHOR_ORCID
    w.editor = user("editor@example.org", "Edith Editor")
    w.second = user("second@example.org", "Sam Second")
    w.journal = Journal(
        name="Journal of Ecology",
        short_name="eco",
        primary_language="en",
        open_for_submissions=True,
        blind_mode=BlindMode.DOUBLE_BLIND,
        review_days=21,
        reviewers_per_paper=1,
        ai_enabled=True,
        allowed_assistants=["REVIEW_ASSISTANT"],
        allowed_providers=["fake"],
    )
    db_session.add_all([w.author, w.editor, w.second, w.journal])
    await db_session.flush()
    db_session.add(
        JournalMembership(
            user_id=w.editor.id, journal_id=w.journal.id, role=RoleEnum.ASSOCIATE_EDITOR
        )
    )
    w.m = Manuscript(
        owner_id=w.author.id,
        journal_id=w.journal.id,
        editorial_state="DESK_REVIEW",
        number=7,
        file_path="",
        original_filename=f"{AUTHOR_NAME} - paper.pdf",
    )
    db_session.add(w.m)
    await db_session.flush()
    person = {
        "position": 1,
        "given_name": "Ada",
        "family_name": "Canaryauthor",
        "display_name": AUTHOR_NAME,
        "email": AUTHOR_EMAIL,
        "orcid_id": AUTHOR_ORCID,
        "orcid_verified": True,
        "credit_roles": [],
        "is_corresponding": True,
        "user_id": str(w.author.id),
        "affiliations": [{"name": AUTHOR_AFFILIATION, "ror_id": None}],
    }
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
            ],
            "contributors": [person],
            "declarations": {
                "funding": [{"funder": "Canaryauthor Fund", "grant": "1"}]
            },
            "references": [f"{AUTHOR_NAME} (2025). Earlier work."],
            "cover_letter": f"Dear editor, from {AUTHOR_NAME}",
            "response_to_reviewers": None,
            "license": {
                "id": "CC-BY-4.0",
                "url": None,
                "agreed_by": str(w.author.id),
                "agreed_at": NOW.isoformat(),
            },
        },
    )
    db_session.add(w.version)
    await db_session.flush()

    contributor = Contributor(
        manuscript_id=w.m.id,
        position=1,
        given_name="Ada",
        family_name="Canaryauthor",
        display_name=AUTHOR_NAME,
        email=AUTHOR_EMAIL,
        orcid_id=AUTHOR_ORCID,
        user_id=w.author.id,
        is_corresponding=True,
    )
    contributor.affiliations = [
        ContributorAffiliation(position=1, name=AUTHOR_AFFILIATION)
    ]
    files = {}
    for component, data in (
        (FileComponent.MANUSCRIPT, _pdf(f"By {AUTHOR_NAME}, {AUTHOR_EMAIL}")),
        (
            FileComponent.BLINDED_MANUSCRIPT,
            _pdf("Methods and results.", who=AUTHOR_NAME),
        ),
    ):
        key = f"journals/{w.journal.id}/{component.value}"
        store[key] = data
        files[component] = File(
            manuscript_id=w.m.id,
            version_id=w.version.id,
            stage=FileStage.SUBMISSION,
            component=component,
            storage_key=key,
            original_filename=f"{AUTHOR_NAME} - {component.value}.pdf",
            media_type="application/pdf",
            size_bytes=len(data),
            uploaded_by=w.author.id,
        )
    db_session.add_all(
        [
            *files.values(),
            contributor,
            ManuscriptText(
                manuscript_id=w.m.id,
                language="en",
                title="On Engines",
                abstract="We study engines.",
                keywords=["engines"],
            ),
            ReviewerSuggestion(
                manuscript_id=w.m.id,
                kind="SUGGESTED",
                name="Pat Canaryauthorpick",
                email="pat@canaryauthor.example.org",
                reason="Canaryauthor's colleague",
            ),
            EditorAssignment(
                manuscript_id=w.m.id, user_id=w.editor.id, is_lead=True, assigned_at=NOW
            ),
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
    w.current = w.editor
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


# ── The driver ────────────────────────────────────────────────────────────


@dataclass
class Driver:
    """Calls routes by their registry template and records which it called;
    every response it hands back is checked for author canaries."""

    client: AsyncClient
    world: World
    called: set[tuple[str, str]] = field(default_factory=set)

    async def call(self, method, template, params=None, expect=200, **kw):
        self.called.add((method, template))
        r = await self.client.request(method, template.format(**(params or {})), **kw)
        assert r.status_code == expect, (method, template, r.status_code, r.text)
        assert_clean(f"{method} {template}", r.text + str(r.headers), AUTHOR_CANARIES)
        return r

    async def download(self, file_id, expect=200) -> bytes | None:
        """Ask for a file as the current user and read its bytes."""
        r = await self.call(
            "GET", "/files/{file_id}/download", {"file_id": file_id}, expect=expect
        )
        if expect != 200:
            return None
        token = r.json()["url"].removeprefix("/files/download/")
        got = await self.call("GET", "/files/download/{token}", {"token": token})
        assert_clean(f"file {file_id}", pdf_texts(got.content), AUTHOR_CANARIES)
        return got.content


async def _run_jobs(world, queue):
    while queue:
        file_tasks.process_review_copy.run(*queue.pop(0))
    # The worker wrote through its own session: reload the files it touched.
    for obj in list(world.db.identity_map.values()):
        if isinstance(obj, File):
            await world.db.refresh(obj)


async def _as(world, user):
    world.current = user


async def _user(db, email) -> User:
    return (await db.execute(select(User).where(User.email == email))).scalar_one()


async def _assignment(db, email) -> ReviewAssignment:
    return (
        await db.execute(
            select(ReviewAssignment)
            .where(ReviewAssignment.invited_email == email)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


@dataclass
class Flow:
    driver: Driver
    reviewer: User
    copy_id: object
    attachment_id: str


@pytest.fixture
async def flow(world, client, queue, sent, tokens, assistant):
    """One double-blind round, driven through every reviewer path."""
    d = Driver(client, world)
    m = world.m

    # The editor starts the round; the worker strips and scans the copy.
    r = await client.post(f"/manuscripts/{m.id}/rounds")
    assert r.status_code == 201, r.text
    await _run_jobs(world, queue)
    copy = await world.db.get(File, r.json()["review_copy_file_id"])
    assert copy.anon_status == AnonStatus.CLEAN, copy.anon_report
    r = await client.post(f"/files/{copy.id}/confirm-review-copy", json={})
    assert r.status_code == 200, r.text

    async def invite(email, name):
        await _as(world, world.editor)
        r = await client.post(
            f"/manuscripts/{m.id}/rounds/1/invitations",
            json={"email": email, "name": name, "message": "Please review."},
        )
        assert r.status_code == 201, r.text

    for email, name in (
        (REVIEWER_EMAIL, REVIEWER_NAME),
        ("decliner@example.org", "Dee Decliner"),
        ("second@example.org", "Sam Second"),
        ("late@example.org", "Lee Late"),
    ):
        await invite(email, name)

    # Invitees, signed out
    await _as(world, None)
    for email in (REVIEWER_EMAIL, "decliner@example.org"):
        r = await d.call(
            "POST", "/review-invitations/peek", json={"token": tokens[email]}
        )
        assert r.json()["title"] == "On Engines"
    await d.call(
        "POST",
        "/review-invitations/decline",
        json={"token": tokens["decliner@example.org"], "reason": "Busy"},
        expect=204,
    )
    await d.call(
        "POST",
        "/review-invitations/register",
        json={
            "token": tokens[REVIEWER_EMAIL],
            "full_name": REVIEWER_NAME,
            "password": "Str0ng-enough!",
            "affiliation": "Canaryreviewer Lab",
        },
        expect=201,
    )
    reviewer = await _user(world.db, REVIEWER_EMAIL)

    # A signed-in invitee accepts
    await _as(world, world.second)
    await d.call(
        "POST",
        "/review-invitations/accept",
        json={"token": tokens["second@example.org"]},
    )

    # The portal, as the canary reviewer
    await _as(world, reviewer)
    [row] = (await d.call("GET", "/reviews/assignments")).json()
    one = {"assignment_id": row["id"]}
    portal = (await d.call("GET", "/reviews/assignments/{assignment_id}", one)).json()
    assert portal["review_copy"]["id"] == str(copy.id)
    await d.call(
        "PUT",
        "/reviews/assignments/{assignment_id}/review",
        one,
        json={
            "recommendation": "MINOR_REVISION",
            "comments_to_author": "The methods need more detail.",
            "confidential_comments": CONFIDENTIAL,
            "answers": {"originality": 4},
        },
    )
    attachment = await d.call(
        "POST",
        "/reviews/assignments/{assignment_id}/attachments",
        one,
        expect=201,
        files={
            "file": (
                f"{REVIEWER_NAME} notes.pdf",
                _pdf("Comments on figure 2.", who=REVIEWER_NAME),
                "application/pdf",
            )
        },
    )
    await _run_jobs(world, queue)  # the stripped copy for authors

    # The review assistant reads the review copy; what the provider was sent
    # has no author canary, nor have its drafts. The reviewer keeps one.
    fake, started = assistant
    r = await d.call(
        "POST", "/reviews/assignments/{assignment_id}/assistant", one, expect=202
    )
    [args] = started
    assert args[2] == copy.storage_key
    ai_tasks.run_full_review(*args)
    assert any("Methods and results" in req.prompt for req in fake.received)
    for req in fake.received:
        assert_clean(
            "assistant request", f"{req.system_prompt}{req.prompt}", AUTHOR_CANARIES
        )
    view = (
        await d.call("GET", "/reviews/assignments/{assignment_id}/assistant", one)
    ).json()
    assert view["status"] == "SUCCESS" and view["comments"], view
    await d.call(
        "PUT",
        "/reviews/assignments/{assignment_id}/assistant/comments/{comment_id}",
        {**one, "comment_id": view["comments"][0]["id"]},
        json={"action": "keep"},
    )

    # Every file of the manuscript, as the reviewer: the review copy and
    # their own upload, nothing else (criterion 5).
    reachable = set()
    for f in (
        await world.db.execute(select(File).where(File.manuscript_id == m.id))
    ).scalars():
        allowed = f.id == copy.id or str(f.id) == attachment.json()["id"]
        if await d.download(f.id, expect=200 if allowed else 404) is not None:
            reachable.add(f.id)
    assert copy.id in reachable and len(reachable) == 2

    await d.call("POST", "/reviews/assignments/{assignment_id}/submit", one)

    # Reminders on a frozen clock: day 3 (invitation), then the second
    # reviewer's due date (review reminder; the late invitation expires).
    late = await _assignment(world.db, "late@example.org")
    await send_reminders(world.db, late.invited_at + 3 * DAY)
    second = await _assignment(world.db, "second@example.org")
    await send_reminders(world.db, second.due_at)

    # Closing tells the second reviewer, who hasn't submitted.
    await _as(world, world.editor)
    r = await client.post(f"/manuscripts/{m.id}/rounds/1/close", json={})
    assert r.status_code == 200, r.text

    # A revision decision, with the canary reviewer's review in its letter
    r = await client.post(
        f"/manuscripts/{m.id}/decisions", json={"type": "MINOR_REVISION"}
    )
    assert r.status_code == 201, r.text
    assert "The methods need more detail." in r.json()["letter_text"]
    r = await client.post(f"/manuscripts/{m.id}/decisions/{r.json()['id']}/send")
    assert r.status_code == 200, r.text

    # The bell, and the timeline route, as each reviewer
    for user in (reviewer, world.second):
        await _as(world, user)
        await d.call("GET", "/notifications")
        await d.call(
            "GET",
            "/manuscripts/{manuscript_id}/timeline",
            {"manuscript_id": m.id},
            expect=404,
        )
    return Flow(d, reviewer, copy.id, attachment.json()["id"])


# ── Forward: no author canary reaches a reviewer or invitee ───────────────


async def test_every_registered_route_was_called_and_is_clean(flow):
    # Each response was checked in Driver.call; here, that none was skipped.
    assert flow.driver.called == registry.ROUTES


async def test_reviewer_notifications_are_clean_and_all_types_covered(
    world, flow, sent
):
    reviewer_addresses = {
        REVIEWER_EMAIL,
        "decliner@example.org",
        "second@example.org",
        "late@example.org",
    }
    to_reviewers = [s for s in sent if s.email in reviewer_addresses]
    # Anything sent to a reviewer is a registered reviewer-facing type...
    assert {s.type for s in to_reviewers} <= registry.NOTIFICATION_TYPES
    # ...and the flow produced every one of them.
    assert {s.type for s in to_reviewers} == registry.NOTIFICATION_TYPES
    for s in to_reviewers:
        email = render(s.type, s.context)
        assert_clean(
            f"{s.type.value} to {s.email}",
            f"{email.subject}\n{email.text}\n{email.html}",
            AUTHOR_CANARIES,
        )


async def test_the_reviewer_timeline_is_clean(world, flow):
    reviewer = flow.reviewer
    ids = (
        await world.db.execute(
            select(ReviewAssignment.id).where(ReviewAssignment.user_id == reviewer.id)
        )
    ).scalars()
    view = ReviewerView(
        reviewer_id=reviewer.id,
        assignment_ids=frozenset(ids),
        staff_ids=frozenset({world.editor.id}),
        author_ids=frozenset({world.author.id}),
        double_blind=True,
    )
    items = await read_timeline(world.db, world.m.id, view)
    assert {i.type for i in items} >= {
        "peer_review.assignment.accepted",
        "peer_review.review.submitted",
    }
    assert_clean("reviewer timeline", str(items), AUTHOR_CANARIES)


async def test_the_round_copy_was_stripped_not_the_source(world, flow, store):
    # A guard on the suite itself: the canaries were there to find.
    source = (
        await world.db.execute(
            select(File).where(File.component == FileComponent.BLINDED_MANUSCRIPT)
        )
    ).scalar_one()
    assert _leaks(pdf_texts(store[source.storage_key]), AUTHOR_CANARIES)
    assert _leaks(source.original_filename, AUTHOR_CANARIES)


# ── Reverse: no reviewer canary reaches the author ────────────────────────


async def test_author_views_and_files_have_no_reviewer_canary(
    world, flow, client, store
):
    await _as(world, world.author)
    m = world.m

    for path in (
        "/me/submissions",
        f"/me/submissions/{m.id}",
        f"/manuscripts/{m.id}/timeline",
        f"/manuscripts/{m.id}/files",
        "/notifications",
        f"/manuscripts/{m.id}",
        f"/manuscripts/{m.id}/rounds",
        f"/manuscripts/{m.id}/reviews",
        f"/manuscripts/{m.id}/decisions",
    ):
        r = await client.get(path)
        assert r.status_code in (200, 404), (path, r.text)
        assert_clean(f"author GET {path}", r.text + str(r.headers), REVIEWER_CANARIES)

    # The decision as the author gets it: the review by alias, its copy
    [decision] = (await client.get(f"/manuscripts/{m.id}/decisions")).json()
    assert decision["reviews"] == [
        {"alias": "Reviewer 1", "comments_to_author": "The methods need more detail."}
    ]
    assert len(decision["attachments"]) == 1

    # The author gets the stripped copy of the reviewer's attachment, never
    # the upload, and nothing in any file names the reviewer.
    got = set()
    for f in (
        await world.db.execute(select(File).where(File.manuscript_id == m.id))
    ).scalars():
        r = await client.get(f"/files/{f.id}/download")
        if r.status_code == 404:
            continue
        assert r.status_code == 200, r.text
        assert_clean(f"link {f.id}", r.text, REVIEWER_CANARIES)
        body = await client.get(r.json()["url"])
        assert body.status_code == 200
        assert_clean(
            f"author file {f.stage.value}",
            pdf_texts(body.content) + str(body.headers),
            REVIEWER_CANARIES,
        )
        got.add((f.stage, f.derived_from_id is not None))
    assert (FileStage.REVIEW_ATTACHMENT, True) in got
    assert (FileStage.REVIEW_ATTACHMENT, False) not in got

    # A guard on the suite itself: the reviewer's upload did carry the canary.
    upload = await world.db.get(File, flow.attachment_id)
    assert _leaks(pdf_texts(store[upload.storage_key]), REVIEWER_CANARIES)


async def test_author_notifications_have_no_reviewer_canary(world, flow, sent):
    to_author = [s for s in sent if s.email == AUTHOR_EMAIL]
    assert NotificationType.DECISIONS_DECISION in {s.type for s in to_author}
    for s in to_author:
        email = render(s.type, s.context)
        assert_clean(
            s.type.value,
            f"{email.subject}\n{email.text}\n{email.html}",
            REVIEWER_CANARIES,
        )


async def test_the_round_was_double_blind(world, flow):
    rnd = (await world.db.execute(select(ReviewRound))).scalar_one()
    assert rnd.blind_mode == "DOUBLE_BLIND"
