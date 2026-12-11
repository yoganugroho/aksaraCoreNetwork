"""
Invitations and accepting (SPEC-peer-review R2, task P3; criteria 2–4): the
double-blind gate, who can't be invited and who needs the editor's
confirmation, the invitee view and email, accepting (signed in, or
registering with the invited address), declining, cancel, resend, extend,
and the stable alias. Real database (create_all); tokens are captured.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models import DomainEvent, Notification
from app.models.action_token import ActionToken
from app.models.contributor import Contributor
from app.models.editor_assignment import EditorAssignment
from app.models.file import AnonStatus, File, FileComponent, FileStage
from app.models.journal import BlindMode, Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.manuscript_text import ManuscriptText
from app.models.manuscript_version import ManuscriptVersion
from app.models.review_assignment import ReviewAssignment
from app.models.reviewer_suggestion import ReviewerSuggestion
from app.models.user import User
from app.peer_review import invitations
from app.workers import file_tasks

NOW = datetime.now(UTC)
INVITEE_FIELDS = {
    "invited_name",
    "invited_email",
    "journal_name",
    "title",
    "abstract",
    "review_days",
    "editor_message",
}


@pytest.fixture(autouse=True)
def no_jobs(monkeypatch):
    monkeypatch.setattr(
        file_tasks.process_review_copy, "apply_async", lambda *a, **k: None
    )


@pytest.fixture
def tokens(monkeypatch):
    issued = {}
    original = invitations.issue_action_token

    def capture(db, **kw):
        issued[kw["email"].lower()] = original(db, **kw)
        return issued[kw["email"].lower()]

    monkeypatch.setattr(invitations, "issue_action_token", capture)
    return issued


class World:
    pass


@pytest.fixture
async def world(db_session):
    w = World()

    def user(name, verified=True):
        return User(
            email=f"{name}@example.org",
            hashed_password="x",
            full_name=name.title(),
            is_verified=verified,
        )

    w.author, w.editor, w.other, w.reviewer, w.reviewer2, w.unverified = (
        user("author"),
        user("editor"),
        user("other"),
        user("reviewer"),
        user("second"),
        user("fresh", False),
    )
    w.journal = Journal(
        name="Journal of Ecology",
        short_name="eco",
        primary_language="en",
        open_for_submissions=True,
        blind_mode=BlindMode.SINGLE_BLIND,
        review_days=21,
    )
    db_session.add_all(
        [w.author, w.editor, w.other, w.reviewer, w.reviewer2, w.unverified, w.journal]
    )
    await db_session.flush()
    for u in (w.editor, w.other):
        db_session.add(
            JournalMembership(
                user_id=u.id, journal_id=w.journal.id, role=RoleEnum.ASSOCIATE_EDITOR
            )
        )
    w.m = Manuscript(
        owner_id=w.author.id,
        journal_id=w.journal.id,
        editorial_state="DESK_REVIEW",
        number=1,
        file_path="",
        original_filename="",
    )
    db_session.add(w.m)
    await db_session.flush()
    v = ManuscriptVersion(manuscript_id=w.m.id, number=1, submitted_at=NOW)
    db_session.add(v)
    await db_session.flush()
    for component in (FileComponent.MANUSCRIPT, FileComponent.BLINDED_MANUSCRIPT):
        db_session.add(
            File(
                manuscript_id=w.m.id,
                version_id=v.id,
                stage=FileStage.SUBMISSION,
                component=component,
                storage_key=f"k-{component.value}",
                original_filename="m.pdf",
                media_type="application/pdf",
            )
        )
    db_session.add_all(
        [
            ManuscriptText(
                manuscript_id=w.m.id,
                language="en",
                title="On Engines",
                abstract="We study engines.",
            ),
            Contributor(
                manuscript_id=w.m.id,
                position=1,
                display_name="Ada Author",
                email="author@example.org",
                user_id=w.author.id,
                is_corresponding=True,
            ),
            Contributor(
                manuscript_id=w.m.id,
                position=2,
                display_name="Co Author",
                email="co@example.org",
            ),
            EditorAssignment(
                manuscript_id=w.m.id, user_id=w.editor.id, is_lead=True, assigned_at=NOW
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


@pytest.fixture
async def round1(world, client):
    r = await client.post(f"/manuscripts/{world.m.id}/rounds")
    assert r.status_code == 201, r.text
    return r.json()


def _invite_url(w, n=1):
    return f"/manuscripts/{w.m.id}/rounds/{n}/invitations"


async def _invite(client, w, email="reviewer@example.org", name="Rev", **kw):
    return await client.post(_invite_url(w), json={"email": email, "name": name, **kw})


async def _assignment(db_session, email):
    return (
        await db_session.execute(
            select(ReviewAssignment)
            .where(ReviewAssignment.invited_email == email)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


# ── Inviting (criteria 2 and 3) ───────────────────────────────────────────


async def test_double_blind_waits_for_the_confirmed_review_copy(
    world, client, db_session
):
    world.journal.blind_mode = BlindMode.DOUBLE_BLIND
    await db_session.commit()
    body = (await client.post(f"/manuscripts/{world.m.id}/rounds")).json()
    r = await _invite(client, world)
    assert r.status_code == 409 and r.json()["detail"]["type"].endswith(
        "/review-copy-not-released"
    )

    copy = await db_session.get(File, uuid.UUID(body["review_copy_file_id"]))
    copy.anon_status, copy.confirmed_at = AnonStatus.CLEAN, NOW
    await db_session.commit()
    assert (await _invite(client, world)).status_code == 201


async def test_invite_sends_the_invitee_email(
    world, client, round1, db_session, tokens
):
    r = await _invite(client, world, message="Your expertise fits.")
    assert r.status_code == 201, r.text
    assert (r.json()["status"], r.json()["alias"]) == ("INVITED", None)
    note = (
        await db_session.execute(
            select(Notification).where(Notification.type == "peer_review.invitation")
        )
    ).scalar_one()
    assert note.recipient_email == "reviewer@example.org"
    assert "On Engines" in note.body_text and "Your expertise fits." in note.body_text
    for leak in (
        "Ada Author",
        "Co Author",
        "author@example.org",
        tokens["reviewer@example.org"],
    ):
        assert leak not in note.body_text
    expiry = (await db_session.execute(select(ActionToken.expires_at))).scalar_one()
    assert timedelta(days=6, hours=23) < expiry - datetime.now(UTC) <= timedelta(days=7)
    event = (
        await db_session.execute(
            select(DomainEvent.payload).where(
                DomainEvent.type == "peer_review.assignment.invited"
            )
        )
    ).scalar_one()
    assert event == {"assignment_id": r.json()["id"]}


@pytest.mark.parametrize("email", ["author@example.org", "CO@example.org"])
async def test_authors_cant_be_invited(world, client, round1, email):
    r = await _invite(client, world, email=email)
    assert r.status_code == 422 and r.json()["detail"]["type"].endswith(
        "/author-cannot-review"
    )


async def test_an_excluded_reviewer_needs_confirmation(
    world, client, round1, db_session
):
    db_session.add(
        ReviewerSuggestion(
            manuscript_id=world.m.id,
            kind="EXCLUDED",
            name="Rival",
            email="rival@example.org",
        )
    )
    await db_session.commit()
    r = await _invite(client, world, email="RIVAL@example.org", name="Someone")
    assert r.status_code == 409 and r.json()["detail"]["type"].endswith(
        "/confirm-needed"
    )
    assert r.json()["detail"]["warnings"] == [
        "The authors asked that this reviewer not be invited."
    ]
    assert (
        await _invite(
            client, world, email="rival@example.org", name="Someone", confirm=True
        )
    ).status_code == 201


async def test_someone_who_declined_before_needs_confirmation(
    world, client, round1, tokens
):
    await _invite(client, world)
    await client.post(
        "/review-invitations/decline", json={"token": tokens["reviewer@example.org"]}
    )
    r = await _invite(client, world)
    assert r.status_code == 409
    assert r.json()["detail"]["warnings"] == [
        "This reviewer declined an earlier invitation for this manuscript."
    ]
    assert (await _invite(client, world, confirm=True)).status_code == 201


async def test_one_invitation_in_play_per_address(world, client, round1):
    await _invite(client, world)
    r = await _invite(client, world, email="Reviewer@Example.org")
    assert r.status_code == 409 and r.json()["detail"]["type"].endswith(
        "/already-invited"
    )


@pytest.mark.parametrize(
    ("who", "code"), [("other", 404), ("reviewer", 404), ("author", 404)]
)
async def test_only_the_handling_editor_or_eic_invites(
    world, client, round1, who, code
):
    world.current = getattr(world, who)
    assert (await _invite(client, world)).status_code == code


# ── The invitee (criterion 4) ─────────────────────────────────────────────


async def test_the_invitee_view_has_no_author_fields(world, client, round1, tokens):
    await _invite(client, world, message="Hello")
    world.current = None  # the link works signed out
    r = await client.post(
        "/review-invitations/peek", json={"token": tokens["reviewer@example.org"]}
    )
    assert r.status_code == 200
    assert set(r.json()) == INVITEE_FIELDS
    assert (r.json()["title"], r.json()["abstract"], r.json()["review_days"]) == (
        "On Engines",
        "We study engines.",
        21,
    )
    assert "Ada" not in str(r.json())


async def test_accept_signed_in(world, client, round1, db_session, tokens):
    await _invite(client, world)
    world.current = world.reviewer
    r = await client.post(
        "/review-invitations/accept", json={"token": tokens["reviewer@example.org"]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["alias"] == "Reviewer 1"
    a = await _assignment(db_session, "reviewer@example.org")
    assert (a.status, a.user_id) == ("ACCEPTED", world.reviewer.id)
    assert (
        timedelta(days=20, hours=23)
        < a.due_at - datetime.now(UTC)
        <= timedelta(days=21)
    )
    member = (
        await db_session.execute(
            select(JournalMembership.role).where(
                JournalMembership.user_id == world.reviewer.id
            )
        )
    ).scalar_one()
    assert member == RoleEnum.REVIEWER

    # The link worked once
    r = await client.post(
        "/review-invitations/accept", json={"token": tokens["reviewer@example.org"]}
    )
    assert r.status_code == 400


async def test_accept_needs_a_verified_email(world, client, round1, tokens):
    await _invite(client, world)
    world.current = world.unverified
    r = await client.post(
        "/review-invitations/accept", json={"token": tokens["reviewer@example.org"]}
    )
    assert r.status_code == 403
    # The token is still good after the refusal
    world.current = world.reviewer
    r = await client.post(
        "/review-invitations/accept", json={"token": tokens["reviewer@example.org"]}
    )
    assert r.status_code == 200


async def test_an_author_signed_in_cant_accept(world, client, round1, tokens):
    await _invite(client, world)
    world.current = world.author
    r = await client.post(
        "/review-invitations/accept", json={"token": tokens["reviewer@example.org"]}
    )
    assert r.status_code == 422


async def test_register_with_the_invited_address_and_accept(
    world, client, round1, db_session, tokens
):
    await _invite(client, world, email="newcomer@example.org", name="New")
    world.current = None
    r = await client.post(
        "/review-invitations/register",
        json={
            "token": tokens["newcomer@example.org"],
            "full_name": "Nina Newcomer",
            "password": "Str0ng-enough!",
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["alias"] == "Reviewer 1"
    user = (
        await db_session.execute(
            select(User).where(User.email == "newcomer@example.org")
        )
    ).scalar_one()
    assert user.is_verified  # decision 2: the link proved the address
    assert (await _assignment(db_session, "newcomer@example.org")).user_id == user.id


async def test_register_refuses_an_address_with_an_account(
    world, client, round1, tokens
):
    await _invite(client, world)
    r = await client.post(
        "/review-invitations/register",
        json={
            "token": tokens["reviewer@example.org"],
            "full_name": "R",
            "password": "Str0ng-enough!",
        },
    )
    assert r.status_code == 409


async def test_decline(world, client, round1, db_session, tokens):
    await _invite(client, world)
    r = await client.post(
        "/review-invitations/decline",
        json={
            "token": tokens["reviewer@example.org"],
            "reason": "Too busy",
            "suggested_alternate": "Dr X",
        },
    )
    assert r.status_code == 204
    a = await _assignment(db_session, "reviewer@example.org")
    assert (a.status, a.decline_reason, a.suggested_alternate) == (
        "DECLINED",
        "Too busy",
        "Dr X",
    )
    r = await client.post(
        "/review-invitations/peek", json={"token": tokens["reviewer@example.org"]}
    )
    assert r.status_code == 400


async def test_an_expired_link_is_refused(world, client, round1, db_session, tokens):
    await _invite(client, world)
    await db_session.execute(
        update(ActionToken).values(expires_at=NOW - timedelta(minutes=1))
    )
    await db_session.commit()
    r = await client.post(
        "/review-invitations/peek", json={"token": tokens["reviewer@example.org"]}
    )
    assert r.status_code == 400


# ── Cancel, resend, extend ────────────────────────────────────────────────


async def test_cancel_resend_extend(world, client, round1, db_session, tokens):
    first = (await _invite(client, world)).json()
    old = tokens["reviewer@example.org"]
    r = await client.post(f"/review-assignments/{first['id']}/resend")
    assert r.status_code == 200
    assert (
        await client.post("/review-invitations/peek", json={"token": old})
    ).status_code == 400
    new = tokens["reviewer@example.org"]
    assert (
        await client.post("/review-invitations/peek", json={"token": new})
    ).status_code == 200

    r = await client.post(
        f"/review-assignments/{first['id']}/extend",
        json={"due_at": (NOW + timedelta(days=30)).isoformat()},
    )
    assert r.status_code == 409  # not accepted yet

    world.current = world.reviewer
    await client.post("/review-invitations/accept", json={"token": new})
    world.current = world.editor
    later = NOW + timedelta(days=40)
    r = await client.post(
        f"/review-assignments/{first['id']}/extend", json={"due_at": later.isoformat()}
    )
    assert r.status_code == 200
    r = await client.post(
        f"/review-assignments/{first['id']}/extend",
        json={"due_at": (NOW - timedelta(days=1)).isoformat()},
    )
    assert r.status_code == 422

    r = await client.post(f"/review-assignments/{first['id']}/cancel")
    assert r.json()["status"] == "CANCELLED"
    listed = (await client.get(_invite_url(world))).json()
    assert [(x["status"], x["alias"]) for x in listed] == [("CANCELLED", "Reviewer 1")]


# ── Stable aliases (decision 3) ───────────────────────────────────────────


async def test_aliases_are_stable_across_rounds(
    world, client, round1, db_session, tokens
):
    await _invite(client, world)
    await _invite(client, world, email="second@example.org", name="Second")
    for user, email in (
        (world.reviewer2, "second@example.org"),
        (world.reviewer, "reviewer@example.org"),
    ):
        world.current = user
        await client.post("/review-invitations/accept", json={"token": tokens[email]})
    world.current = world.editor
    await client.post(
        f"/manuscripts/{world.m.id}/rounds/1/close", json={"reason": "Next version"}
    )
    world.m.editorial_state = "DESK_REVIEW"
    await db_session.commit()
    assert (await client.post(f"/manuscripts/{world.m.id}/rounds")).status_code == 201

    r = await client.post(
        _invite_url(world, 2), json={"email": "reviewer@example.org", "name": "Rev"}
    )
    assert r.status_code == 201
    world.current = world.reviewer
    r = await client.post(
        "/review-invitations/accept", json={"token": tokens["reviewer@example.org"]}
    )
    assert r.json()["alias"] == "Reviewer 2"  # second to accept in round 1, still 2
