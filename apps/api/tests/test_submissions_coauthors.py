"""
Co-author confirmation (SPEC-submissions R5, task S6; criterion 5): the wait
on submit, confirming and declining by the emailed link, resend, cancel,
expiry, and linking a co-author who confirms while signed in. Real database
(create_all); storage is faked; the raw tokens are captured at issue.
"""

import asyncio
import contextlib
import uuid
from datetime import UTC, datetime, timedelta

import fitz
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models import DomainEvent, Notification
from app.models.action_token import ActionToken
from app.models.contributor import Contributor
from app.models.journal import BlindMode, Journal
from app.models.manuscript import Manuscript
from app.models.user import User
from app.routers.submission_drafts import optional_user
from app.services.storage_service import StorageService
from app.submissions import coauthors, revision


def _pdf() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "A manuscript")
    return doc.tobytes()


PDF = _pdf()


@pytest.fixture(autouse=True)
def storage(monkeypatch):
    monkeypatch.setattr(StorageService, "__init__", lambda self: None)
    monkeypatch.setattr(StorageService, "upload", lambda self, key, f, ct: key)


@pytest.fixture
def tokens(monkeypatch):
    """contributor email -> the latest raw token emailed to it."""
    issued = {}
    original = coauthors.issue_action_token

    def capture(db, **kw):
        issued[kw["email"]] = original(db, **kw)
        return issued[kw["email"]]

    monkeypatch.setattr(coauthors, "issue_action_token", capture)
    return issued


class World:
    pass


@pytest.fixture
async def world(db_session):
    w = World()

    def user(name, **kw):
        return User(
            email=f"{name}@example.org",
            hashed_password="x",
            full_name=name.title(),
            **kw,
        )

    w.author = user("author", is_verified=True)
    w.coauthor = user("coauthor", is_verified=True)
    w.journal = Journal(
        name="Journal of Ecology",
        short_name="eco",
        primary_language="en",
        open_for_submissions=True,
        blind_mode=BlindMode.SINGLE_BLIND,
        default_license="CC-BY-4.0",
        require_coauthor_confirmation=True,
    )
    db_session.add_all([w.author, w.coauthor, w.journal])
    await db_session.commit()
    w.current = w.author
    w.signed_in = None
    return w


@pytest.fixture
async def client(world, db_session):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: world.current
    app.dependency_overrides[optional_user] = lambda: world.signed_in
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


AUTHORS = [
    {"display_name": "Author", "email": "author@example.org", "is_corresponding": True},
    {"display_name": "Charles", "email": "charles@example.org"},
    {"display_name": "Grace", "email": "grace@example.org"},
]


async def _waiting(client, world, authors=AUTHORS):
    mid = (await client.post(f"/journals/{world.journal.id}/manuscripts")).json()["id"]
    await client.put(
        f"/manuscripts/{mid}/texts/en", json={"title": "T", "abstract": "A"}
    )
    await client.put(
        f"/manuscripts/{mid}/declarations",
        json={"declarations": {"ai_use": {"used": False}, "conflicts": {"none": True}}},
    )
    await client.post(
        f"/manuscripts/{mid}/files",
        data={"stage": "SUBMISSION", "component": "MANUSCRIPT"},
        files={"file": ("m.pdf", PDF, "application/pdf")},
    )
    await client.put(f"/manuscripts/{mid}/contributors", json={"contributors": authors})
    r = await client.post(f"/manuscripts/{mid}/submit", json={"license_agreed": True})
    assert r.status_code == 200, r.text
    return mid, r.json()


async def _state(db_session, mid):
    m = await db_session.get(Manuscript, uuid.UUID(mid), populate_existing=True)
    return m.editorial_state, m.number


async def _confirmations(db_session, mid):
    rows = await db_session.execute(
        select(Contributor.display_name, Contributor.confirmation)
        .where(Contributor.manuscript_id == uuid.UUID(mid))
        .order_by(Contributor.position)
        .execution_options(populate_existing=True)
    )
    return rows.all()


async def _notes(db_session, ntype):
    rows = await db_session.execute(
        select(Notification.recipient_email).where(Notification.type == ntype)
    )
    return sorted(rows.scalars())


# ── The wait ──────────────────────────────────────────────────────────────


async def test_submit_waits_for_the_coauthors(world, client, db_session, tokens):
    mid, body = await _waiting(client, world)
    assert body["waiting_for_coauthors"] and body["editorial_state"] == "DRAFT"
    assert body["number"] is None and body["submitted_at"] is None
    assert await _confirmations(db_session, mid) == [
        ("Author", None),
        ("Charles", "PENDING"),
        ("Grace", "PENDING"),
    ]
    assert sorted(tokens) == ["charles@example.org", "grace@example.org"]
    assert await _notes(db_session, "submissions.coauthor_request") == [
        "charles@example.org",
        "grace@example.org",
    ]
    stored = await db_session.execute(
        select(Notification.body_text).where(
            Notification.type == "submissions.coauthor_request"
        )
    )
    assert all(tokens["grace@example.org"] not in b for b in stored.scalars())

    r = await client.put(f"/manuscripts/{mid}/texts/en", json={"title": "Changed"})
    assert r.status_code == 409
    assert r.json()["detail"]["type"].endswith("/waiting-for-coauthors")
    draft = (await client.get(f"/manuscripts/{mid}/draft")).json()
    assert draft["waiting_for_coauthors"]


async def test_every_coauthor_needs_an_email(world, client):
    mid = (await client.post(f"/journals/{world.journal.id}/manuscripts")).json()["id"]
    await client.put(
        f"/manuscripts/{mid}/texts/en", json={"title": "T", "abstract": "A"}
    )
    await client.put(
        f"/manuscripts/{mid}/contributors",
        json={"contributors": [AUTHORS[0], {"display_name": "No email"}]},
    )
    r = await client.post(f"/manuscripts/{mid}/submit", json={"license_agreed": True})
    assert r.status_code == 422
    assert "contributors.1.email" in {e["field"] for e in r.json()["detail"]["errors"]}


# ── Confirm (criterion 5) ─────────────────────────────────────────────────


async def test_the_last_confirmation_submits(world, client, db_session, tokens):
    mid, _ = await _waiting(client, world)
    r = await client.post(
        "/coauthor-confirmations/peek", json={"token": tokens["charles@example.org"]}
    )
    assert r.json() == {
        "contributor_name": "Charles",
        "title": "T",
        "journal_name": "Journal of Ecology",
        "submitter_name": "Author",
    }

    r = await client.post(
        "/coauthor-confirmations/confirm", json={"token": tokens["charles@example.org"]}
    )
    assert r.json() == {"submitted": False}
    assert await _state(db_session, mid) == ("DRAFT", None)

    r = await client.post(
        "/coauthor-confirmations/confirm", json={"token": tokens["grace@example.org"]}
    )
    assert r.json() == {"submitted": True}
    assert await _state(db_session, mid) == ("SUBMITTED", 1)
    assert await _notes(db_session, "submissions.receipt") == ["author@example.org"]

    # A used link can't be used again
    r = await client.post(
        "/coauthor-confirmations/confirm", json={"token": tokens["grace@example.org"]}
    )
    assert r.status_code == 400
    assert r.json()["detail"]["type"].endswith("/invalid-or-expired-link")

    types = await db_session.execute(
        select(DomainEvent.type).where(DomainEvent.type.like("submissions.coauthor.%"))
    )
    assert list(types.scalars()) == ["submissions.coauthor.confirmed"] * 2


async def test_confirming_while_signed_in_links_the_contributor(
    world, client, db_session, tokens
):
    mid, _ = await _waiting(
        client,
        world,
        [AUTHORS[0], {"display_name": "Co", "email": "co-other-address@example.org"}],
    )
    world.signed_in = world.coauthor
    r = await client.post(
        "/coauthor-confirmations/confirm",
        json={"token": tokens["co-other-address@example.org"]},
    )
    assert r.json() == {"submitted": True}
    co = (
        await db_session.execute(
            select(Contributor)
            .where(
                Contributor.manuscript_id == uuid.UUID(mid), Contributor.position == 2
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert (co.user_id, co.confirmation) == (world.coauthor.id, "CONFIRMED")


# ── Decline (criterion 5) ─────────────────────────────────────────────────


async def test_a_decline_returns_the_draft(world, client, db_session, tokens):
    mid, _ = await _waiting(client, world)
    r = await client.post(
        "/coauthor-confirmations/decline",
        json={"token": tokens["charles@example.org"], "reason": "Not my paper"},
    )
    assert r.status_code == 204
    assert await _confirmations(db_session, mid) == [
        ("Author", None),
        ("Charles", "DECLINED"),
        ("Grace", None),
    ]
    assert await _notes(db_session, "submissions.coauthor_declined") == [
        "author@example.org"
    ]
    body = (
        await db_session.execute(
            select(Notification.body_text).where(
                Notification.type == "submissions.coauthor_declined"
            )
        )
    ).scalar_one()
    assert "Not my paper" in body

    # Grace's link is void now, and the draft can be changed again
    r = await client.post(
        "/coauthor-confirmations/confirm", json={"token": tokens["grace@example.org"]}
    )
    assert r.status_code == 400
    # The 400 rolled back the shared test session; the API loads the user afresh.
    await db_session.refresh(world.author)
    r = await client.put(
        f"/manuscripts/{mid}/texts/en", json={"title": "T2", "abstract": "A"}
    )
    assert r.status_code == 200


# ── The submitter: resend, cancel ─────────────────────────────────────────


async def test_resend_replaces_the_link(world, client, db_session, tokens):
    mid, _ = await _waiting(client, world)
    old = tokens["charles@example.org"]
    charles = (
        await db_session.execute(
            select(Contributor.id).where(Contributor.display_name == "Charles")
        )
    ).scalar_one()
    r = await client.post(f"/manuscripts/{mid}/coauthors/{charles}/resend")
    assert r.status_code == 204
    assert tokens["charles@example.org"] != old
    assert (
        await client.post("/coauthor-confirmations/peek", json={"token": old})
    ).status_code == 400
    assert (
        await client.post(
            "/coauthor-confirmations/peek",
            json={"token": tokens["charles@example.org"]},
        )
    ).status_code == 200


async def test_cancel_voids_every_link(world, client, db_session, tokens):
    mid, _ = await _waiting(client, world)
    assert (
        await client.post(f"/manuscripts/{mid}/coauthors/cancel")
    ).status_code == 204
    for token in tokens.values():
        r = await client.post("/coauthor-confirmations/peek", json={"token": token})
        assert r.status_code == 400
    assert [c for _, c in await _confirmations(db_session, mid)] == [None, None, None]
    assert (
        await client.post(f"/manuscripts/{mid}/coauthors/cancel")
    ).status_code == 409


async def test_only_the_submitter_can_resend_or_cancel(world, client, tokens):
    mid, _ = await _waiting(client, world)
    world.current = world.coauthor
    assert (
        await client.post(f"/manuscripts/{mid}/coauthors/cancel")
    ).status_code == 404


# ── Expiry (criterion 5) ──────────────────────────────────────────────────


async def test_an_expired_link_returns_the_draft(world, client, db_session, tokens):
    mid, _ = await _waiting(client, world)
    await db_session.execute(
        update(ActionToken)
        .where(ActionToken.email == "grace@example.org")
        .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    await db_session.commit()

    assert await coauthors.expire_waits(db_session) == 1
    assert [c for _, c in await _confirmations(db_session, mid)] == [None, None, None]
    assert await _notes(db_session, "submissions.coauthor_declined") == [
        "author@example.org"
    ]
    # A second sweep finds nothing
    assert await coauthors.expire_waits(db_session) == 0


async def test_withdrawing_voids_every_link(world, client, db_session, tokens):
    mid, _ = await _waiting(client, world)
    r = await client.post(f"/manuscripts/{mid}/withdraw", json={"reason": "No"})
    assert r.status_code == 200, r.text
    for token in tokens.values():
        r = await client.post("/coauthor-confirmations/peek", json={"token": token})
        assert r.status_code == 400
    assert [c for _, c in await _confirmations(db_session, mid)] == [None, None, None]


# ── Two co-authors at once ────────────────────────────────────────────────


async def test_two_last_confirmations_at_once_submit(
    world, client, db_session, tokens, monkeypatch
):
    """Neither may miss the other's answer and leave the paper a draft."""
    mid, _ = await _waiting(client, world)
    both_answered = asyncio.Barrier(2)
    is_waiting = coauthors.is_waiting

    async def after_both(db, manuscript_id):
        with contextlib.suppress(TimeoutError, asyncio.BrokenBarrierError):
            await asyncio.wait_for(both_answered.wait(), 0.5)
        return await is_waiting(db, manuscript_id)

    monkeypatch.setattr(coauthors, "is_waiting", after_both)
    make = async_sessionmaker(db_session.bind, expire_on_commit=False)

    async def confirm(email):
        async with make() as db:
            return await coauthors.confirm(db, tokens[email], None)

    finished = await asyncio.gather(
        confirm("charles@example.org"), confirm("grace@example.org")
    )
    assert sorted(finished) == [False, True]
    assert await _state(db_session, mid) == ("SUBMITTED", 1)


@pytest.mark.parametrize("other", ["declines", "withdrawn"])
async def test_a_confirmation_crossing_a_decline_or_withdrawal(
    other, world, client, db_session, tokens, monkeypatch
):
    """One waits for the other. They took the link and the manuscript in
    opposite order, so the database stopped one of them: a 500."""
    mid, _ = await _waiting(client, world)
    author = world.current
    make = async_sessionmaker(db_session.bind, expire_on_commit=False)
    link_used, ending = asyncio.Event(), asyncio.Event()
    redeem, end_wait = coauthors.redeem_action_token, coauthors.end_wait

    async def slow_redeem(db, *, token, purpose):
        row = await redeem(db, token=token, purpose=purpose)
        if token == tokens["charles@example.org"]:
            link_used.set()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(ending.wait(), 0.5)
        return row

    async def slow_end_wait(db, m):
        ending.set()
        await asyncio.sleep(0.1)
        await end_wait(db, m)

    monkeypatch.setattr(coauthors, "redeem_action_token", slow_redeem)
    monkeypatch.setattr(coauthors, "end_wait", slow_end_wait)

    async def confirm():
        async with make() as db:
            return await coauthors.confirm(db, tokens["charles@example.org"], None)

    async def end():
        await link_used.wait()
        async with make() as db:
            if other == "declines":
                await coauthors.decline(db, tokens["grace@example.org"], None)
            else:
                await revision.withdraw(db, uuid.UUID(mid), author, "Changed my mind")

    assert await asyncio.gather(confirm(), end()) == [False, None]
    state = "DRAFT" if other == "declines" else "WITHDRAWN"
    assert await _state(db_session, mid) == (state, None)
