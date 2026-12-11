"""
Desk review and desk messages (SPEC-editorial-workflow R3, R4; task W3;
success criteria 4 and 5). Real database (create_all), over HTTP, with real
submissions: draft, submit, assign, then the desk.
"""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.events.read import AuthorView, read_timeline
from app.main import create_app
from app.models import DeskMessage, DomainEvent, Notification
from app.models.domain_event import ActorType
from app.models.journal import BlindMode, Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import EditorialState, Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.user import User

from .test_submissions_views import _draft, _submit, _upload, storage  # noqa: F401

AUTHOR = {"display_name": "Ada Author", "email": "author@example.org"}
CORRESPONDING = {
    "display_name": "Cora Responding",
    "email": "cora@example.org",
    "is_corresponding": True,
}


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
    """A submitted manuscript with `handler` as its lead editor: in DESK_REVIEW."""
    world.current = world.author
    mid = await _draft(
        client, world, title="On Moss", contributors=[AUTHOR, CORRESPONDING]
    )
    r = await _submit(client, mid)
    assert r.status_code == 200, r.text
    world.current = world.eic
    r = await client.post(
        f"/manuscripts/{mid}/editors", json={"user_id": str(world.handler.id)}
    )
    assert r.status_code == 201, r.text
    world.current = world.handler
    return mid


async def _state(db, mid):
    m = await db.get(Manuscript, uuid.UUID(mid))
    await db.refresh(m)
    return m.editorial_state


async def _versions(db, mid):
    found = await db.execute(
        select(ManuscriptVersion)
        .where(ManuscriptVersion.manuscript_id == uuid.UUID(mid))
        .order_by(ManuscriptVersion.number)
    )
    return list(found.scalars())


async def _notes(db, type_):
    found = await db.execute(
        select(Notification.recipient_email, Notification.body_text).where(
            Notification.type == type_
        )
    )
    return sorted(found.all())


async def _return(client, mid, body="Please fix the format."):
    return await client.post(
        f"/manuscripts/{mid}/desk/return",
        json={"template_id": "return-fixes", "body": body, "reasons": ["formatting"]},
    )


async def _resubmit(client, world, mid):
    world.current = world.author
    await _upload(client, mid)
    # No response to reviewers: a desk return had none (submissions R7).
    r = await _submit(client, mid)
    assert r.status_code == 200, r.text
    world.current = world.handler


# ── The page ────────────────────────────────────────────────────────────────


async def test_the_desk_page_has_the_context_and_the_actions(client, world, mid):
    r = await client.get(f"/manuscripts/{mid}/desk")
    assert r.status_code == 200, r.text
    page = r.json()
    sub = page["submission"]
    assert sub["id"] == mid
    assert sub["submitted"]["cover_letter"] == "Dear editor"
    assert sub["submitted"]["declarations"]
    assert [f["component"] for f in sub["files"]] == ["MANUSCRIPT"]
    assert sub["contributor_changes"] is None
    assert [e["user_id"] for e in page["editors"]] == [str(world.handler.id)]
    assert page["actions"] == ["desk_reject", "return", "send_to_review"]
    assert {t["id"] for t in page["templates"]} >= {"desk-reject-scope", "return-fixes"}
    assert "formatting" in {x["id"] for x in page["reasons"]}
    assert page["messages"] == []
    assert page["decisions"] == []
    assert page["submission_check"] is None

    world.current = world.eic
    assert (await client.get(f"/manuscripts/{mid}/desk")).status_code == 200


@pytest.mark.parametrize("who,status", [("ae", 404), ("manager", 403), ("author", 404)])
async def test_only_the_handling_editor_or_eic(client, world, mid, who, status):
    world.current = getattr(world, who)
    assert (await client.get(f"/manuscripts/{mid}/desk")).status_code == status
    r = await _return(client, mid)
    assert r.status_code == status


async def test_a_template_is_rendered_for_the_editor_to_edit(client, world, mid):
    r = await client.post(
        f"/manuscripts/{mid}/desk/render",
        json={
            "template_id": "return-fixes",
            "reasons": ["formatting", "missing-files"],
        },
    )
    assert r.status_code == 200, r.text
    text = r.json()["text"]
    for part in (
        "Dear Cora Responding",
        "ECO-0001",
        "“On Moss”",
        "Journal of Ecology",
        "Handler",
        "- The manuscript doesn't follow the journal's format",
        "- Files are missing",
    ):
        assert part in text

    bad = await client.post(
        f"/manuscripts/{mid}/desk/render", json={"template_id": "nope", "reasons": []}
    )
    assert bad.status_code == 422


# ── Desk reject ─────────────────────────────────────────────────────────────


async def test_desk_reject_stores_and_sends_the_edited_message(
    client, world, mid, db_session
):
    edited = "Dear Cora,\n\nNot for us, sorry.\n\nHandler"
    r = await client.post(
        f"/manuscripts/{mid}/desk/reject",
        json={"template_id": "desk-reject-scope", "body": edited},
    )
    assert r.status_code == 200, r.text
    assert await _state(db_session, mid) == EditorialState.DESK_REJECTED.value

    [msg] = (await db_session.execute(select(DeskMessage))).scalars().all()
    assert (msg.kind, msg.body, msg.reasons, msg.sent_by_id) == (
        "DESK_REJECT",
        edited,
        [],
        world.handler.id,
    )
    [v1] = await _versions(db_session, mid)
    assert msg.version_id == v1.id

    notes = await _notes(db_session, "editorial_workflow.desk_rejected")
    assert [n[0] for n in notes] == ["author@example.org", "cora@example.org"]
    assert all("Not for us, sorry." in body for _, body in notes)

    m = await db_session.get(Manuscript, uuid.UUID(mid))
    timeline = await read_timeline(
        db_session,
        m.id,
        AuthorView(
            staff_ids=frozenset({world.handler.id}),
            author_ids=frozenset({world.author.id}),
        ),
    )
    assert "editorial_workflow.manuscript.desk_rejected" in [t.type for t in timeline]

    # Final: nothing more from the desk.
    again = await client.post(
        f"/manuscripts/{mid}/desk/reject",
        json={"template_id": "desk-reject-scope", "body": edited},
    )
    assert again.status_code == 409


@pytest.mark.parametrize(
    "path,body",
    [
        ("reject", {"template_id": "return-fixes", "body": "x"}),
        ("reject", {"template_id": "desk-reject-scope", "body": "  "}),
        ("return", {"template_id": "return-fixes", "body": "x", "reasons": []}),
        ("return", {"template_id": "return-fixes", "body": "x", "reasons": ["nope"]}),
        (
            "return",
            {"template_id": "desk-reject-scope", "body": "x", "reasons": ["other"]},
        ),
    ],
)
async def test_invalid_messages_change_nothing(client, mid, db_session, path, body):
    r = await client.post(f"/manuscripts/{mid}/desk/{path}", json=body)
    assert r.status_code == 422, r.text
    assert await _state(db_session, mid) == EditorialState.DESK_REVIEW.value
    assert (await db_session.execute(select(DeskMessage))).first() is None


# ── Return, resubmit, go to decision (criteria 4 and 5) ─────────────────────


async def test_return_opens_a_version_and_resubmitting_comes_back_to_the_desk(
    client, world, mid, db_session
):
    [v1] = await _versions(db_session, mid)
    snapshot, submitted_at = v1.snapshot, v1.submitted_at

    r = await _return(client, mid)
    assert r.status_code == 200, r.text
    assert r.json()["reasons"] == ["formatting"]
    assert await _state(db_session, mid) == EditorialState.RETURNED_TO_AUTHOR.value
    v1_again, v2 = await _versions(db_session, mid)
    assert v2.number == 2 and v2.submitted_at is None
    await db_session.refresh(v1_again)
    assert (v1_again.snapshot, v1_again.submitted_at) == (snapshot, submitted_at)

    notes = await _notes(db_session, "editorial_workflow.returned")
    assert [n[0] for n in notes] == ["author@example.org", "cora@example.org"]
    assert all("Please fix the format." in body for _, body in notes)

    # The desk can't act while it's with the author.
    world.current = world.handler
    assert (await client.get(f"/manuscripts/{mid}/desk")).json()["actions"] == []

    await _resubmit(client, world, mid)
    assert await _state(db_session, mid) == EditorialState.DESK_REVIEW.value
    editors = (await client.get(f"/manuscripts/{mid}/editors")).json()
    assert [(e["user_id"], e["is_lead"]) for e in editors] == [
        (str(world.handler.id), True)
    ]

    found = await db_session.execute(
        select(DomainEvent.type, DomainEvent.actor_type)
        .where(DomainEvent.manuscript_id == uuid.UUID(mid))
        .order_by(DomainEvent.seq)
    )
    tail = found.all()[-2:]
    assert tail == [
        ("submissions.manuscript.submitted", ActorType.USER),
        ("editorial_workflow.desk_review.started", ActorType.SYSTEM),
    ]

    page = (await client.get(f"/manuscripts/{mid}/desk")).json()
    assert [x["kind"] for x in page["messages"]] == ["RETURN"]
    assert page["actions"][-1] == "go_to_decision"


async def test_go_to_decision_only_for_a_revision(client, world, mid, db_session):
    r = await client.post(f"/manuscripts/{mid}/desk/go-to-decision")
    assert r.status_code == 409
    assert await _state(db_session, mid) == EditorialState.DESK_REVIEW.value

    await _return(client, mid)
    await _resubmit(client, world, mid)
    r = await client.post(f"/manuscripts/{mid}/desk/go-to-decision")
    assert r.status_code == 200, r.text
    assert r.json()["editorial_state"] == EditorialState.AWAITING_DECISION.value
