"""
Starting production and copyedit rounds (SPEC-production R1, R2; task T3;
criteria 1 and 2). Real database (create_all); storage is faked.
"""

import uuid
from datetime import UTC, datetime

import fitz
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.editorial_workflow import transitions
from app.events.registry import get_event_type
from app.main import create_app
from app.models import CopyeditRound, CopyeditSkip
from app.models.contributor import Contributor
from app.models.domain_event import DomainEvent
from app.models.editor_assignment import EditorAssignment
from app.models.file import File, FileStage
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.user import User
from app.production import events
from app.services.storage_service import StorageService

NOW = datetime.now(UTC)


class World:
    pass


def _user(name):
    return User(
        email=f"{name}@example.org",
        hashed_password="x",
        full_name=name.title(),
        is_verified=True,
    )


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    monkeypatch.setattr(StorageService, "__init__", lambda self: None)
    monkeypatch.setattr(StorageService, "upload", lambda self, key, f, ct: key)


@pytest.fixture
async def world(db_session):
    w = World()
    names = (
        "author",
        "corresponding",
        "coauthor",
        "handler",
        "unassigned",
        "eic",
        "manager",
        "staffauthor",
        "outsider",
    )
    for n in names:
        setattr(w, n, _user(n))
    w.journal = Journal(
        name="Journal of Ecology", short_name="eco", primary_language="en"
    )
    db_session.add_all([getattr(w, n) for n in names] + [w.journal])
    await db_session.flush()
    for user, role in (
        (w.handler, RoleEnum.ASSOCIATE_EDITOR),
        (w.unassigned, RoleEnum.ASSOCIATE_EDITOR),
        (w.eic, RoleEnum.EDITOR_IN_CHIEF),
        (w.manager, RoleEnum.JOURNAL_MANAGER),
        (w.staffauthor, RoleEnum.EDITOR_IN_CHIEF),
    ):
        db_session.add(
            JournalMembership(user_id=user.id, journal_id=w.journal.id, role=role)
        )
    w.m = Manuscript(
        owner_id=w.author.id,
        journal_id=w.journal.id,
        editorial_state="ACCEPTED",
        number=7,
        file_path="",
        original_filename="",
    )
    db_session.add(w.m)
    await db_session.flush()
    w.v1 = ManuscriptVersion(manuscript_id=w.m.id, number=1, submitted_at=NOW)
    db_session.add(w.v1)
    await db_session.flush()
    w.v2 = ManuscriptVersion(manuscript_id=w.m.id, number=2, submitted_at=NOW)
    db_session.add(w.v2)
    for position, user, corresponding in (
        (1, w.corresponding, True),
        (2, w.coauthor, False),
        (3, w.staffauthor, False),
    ):
        db_session.add(
            Contributor(
                manuscript_id=w.m.id,
                position=position,
                display_name=user.full_name,
                user_id=user.id,
                is_corresponding=corresponding,
            )
        )
    db_session.add(
        EditorAssignment(
            manuscript_id=w.m.id, user_id=w.handler.id, is_lead=True, assigned_at=NOW
        )
    )
    await db_session.commit()
    w.current = w.handler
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


def _pdf() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Copyedited text")
    return doc.tobytes()


def _url(world, tail):
    return f"/manuscripts/{world.m.id}/production/{tail}"


async def _send(client, world, note="Please check the edits", data=None):
    return await client.post(
        _url(world, "copyedit-rounds"),
        data={"note": note},
        files={"file": ("edited.pdf", data or _pdf(), "application/pdf")},
    )


async def _answer(client, world, number, action, note=None, data=None):
    files = {"file": ("mine.pdf", data, "application/pdf")} if data else None
    return await client.post(
        _url(world, f"copyedit-rounds/{number}/{action}"),
        data={"note": note} if note is not None else {},
        files=files,
    )


async def _events(db, type_):
    found = await db.execute(select(DomainEvent).where(DomainEvent.type == type_))
    return list(found.scalars())


async def _state(db, world):
    await db.refresh(world.m)
    return world.m.editorial_state


# ── Events ────────────────────────────────────────────────────────────────


def test_event_names_match_the_workflow_table():
    """production/events.py spells the names out, like decisions does."""
    assert events.COPYEDIT_SENT == transitions.COPYEDIT_SENT
    assert events.COPYEDIT_SKIPPED == transitions.COPYEDIT_SKIPPED
    assert events.COPYEDIT_APPROVED == transitions.COPYEDIT_APPROVED
    for name in (
        events.COPYEDIT_SENT,
        events.COPYEDIT_SKIPPED,
        events.COPYEDIT_APPROVED,
        events.COPYEDIT_CHANGES_REQUESTED,
    ):
        assert get_event_type(name).author_visible, name


# ── Skip (R1) ─────────────────────────────────────────────────────────────


async def test_skipping_copyedit(world, client, db_session):
    r = await client.post(
        _url(world, "skip-copyedit"), json={"note": "Author formatted it"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["editorial_state"] == "IN_PRODUCTION"
    assert await _state(db_session, world) == "IN_PRODUCTION"
    skip = await db_session.scalar(select(CopyeditSkip))
    assert (skip.note, skip.skipped_by) == ("Author formatted it", world.handler.id)
    [ev] = await _events(db_session, events.COPYEDIT_SKIPPED)
    assert ev.actor_id == world.handler.id and ev.manuscript_id == world.m.id


async def test_skip_needs_a_note_and_the_right_state(world, client, db_session):
    r = await client.post(_url(world, "skip-copyedit"), json={"note": "  "})
    assert r.status_code == 422
    world.m.editorial_state = "IN_COPYEDIT"
    await db_session.commit()
    r = await client.post(_url(world, "skip-copyedit"), json={"note": "x"})
    assert r.status_code == 409


@pytest.mark.parametrize(
    ("who", "status"),
    [
        ("manager", 403),  # not in RUNS_PRODUCTION (decision 1)
        ("unassigned", 404),  # an associate editor sees only their papers
        ("staffauthor", 404),  # an author never acts as staff (path 9)
        ("author", 404),
        ("outsider", 404),
    ],
)
async def test_who_may_run_production(world, client, who, status):
    world.current = getattr(world, who)
    r = await client.post(_url(world, "skip-copyedit"), json={"note": "x"})
    assert r.status_code == status
    r = await _send(client, world)
    assert r.status_code == status


async def test_the_eic_may_run_production(world, client):
    world.current = world.eic
    assert (await _send(client, world)).status_code == 201


# ── Rounds (R2) ───────────────────────────────────────────────────────────


async def test_sending_the_first_round(world, client, db_session):
    r = await _send(client, world)
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["number"], body["status"]) == (1, "OPEN")
    assert body["editor_note"] == "Please check the edits"
    assert await _state(db_session, world) == "IN_COPYEDIT"
    rnd = await db_session.get(CopyeditRound, uuid.UUID(body["id"]))
    f = await db_session.get(File, rnd.editor_file_id)
    # The accepted version is the latest one (R1)
    assert (f.stage, f.version_id, rnd.version_id) == (
        FileStage.COPYEDIT,
        world.v2.id,
        world.v2.id,
    )
    [ev] = await _events(db_session, events.COPYEDIT_SENT)
    assert ev.payload == {"round_id": str(rnd.id)}


async def test_one_open_round_at_a_time(world, client):
    assert (await _send(client, world)).status_code == 201
    r = await _send(client, world)
    assert r.status_code == 409
    assert r.json()["detail"]["type"].endswith("/round-open")


async def test_send_refuses_a_bad_file_or_note_or_state(world, client, db_session):
    assert (await _send(client, world, data=b"MZ\x90\x00 not a pdf")).status_code == 415
    assert (await _send(client, world, note=" ")).status_code == 422
    world.m.editorial_state = "AWAITING_DECISION"
    await db_session.commit()
    assert (await _send(client, world)).status_code == 409


async def test_changes_then_a_second_round_then_approval(world, client, db_session):
    await _send(client, world)

    world.current = world.corresponding
    r = await _answer(client, world, 1, "request-changes", "Table 2 is wrong", _pdf())
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CHANGES_REQUESTED"
    first = await db_session.get(CopyeditRound, uuid.UUID(r.json()["id"]))
    assert first.answered_by == world.corresponding.id
    mine = await db_session.get(File, first.author_file_id)
    assert (mine.stage, mine.uploaded_by) == (
        FileStage.COPYEDIT,
        world.corresponding.id,
    )
    assert await _state(db_session, world) == "IN_COPYEDIT"

    world.current = world.handler
    r = await _send(client, world, note="Fixed table 2")
    assert (r.status_code, r.json()["number"]) == (201, 2)

    world.current = world.author
    r = await _answer(client, world, 2, "approve")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "APPROVED"
    assert await _state(db_session, world) == "IN_PRODUCTION"
    [ev] = await _events(db_session, events.COPYEDIT_APPROVED)
    assert ev.actor_id == world.author.id
    assert len(await _events(db_session, events.COPYEDIT_CHANGES_REQUESTED)) == 1
    assert len(await _events(db_session, events.COPYEDIT_SENT)) == 2


async def test_answer_rules(world, client):
    await _send(client, world)
    world.current = world.author
    assert (await _answer(client, world, 1, "request-changes")).status_code == 422
    assert (await _answer(client, world, 2, "approve")).status_code == 404
    assert (await _answer(client, world, 1, "approve")).status_code == 200
    # A second answer is refused
    assert (await _answer(client, world, 1, "approve")).status_code == 409


@pytest.mark.parametrize(
    ("who", "status"),
    [
        ("coauthor", 403),  # an author, but not the corresponding one
        ("handler", 403),  # staff can't answer for the author
        ("outsider", 404),
    ],
)
async def test_who_may_answer(world, client, who, status):
    await _send(client, world)
    world.current = getattr(world, who)
    assert (await _answer(client, world, 1, "approve")).status_code == status
