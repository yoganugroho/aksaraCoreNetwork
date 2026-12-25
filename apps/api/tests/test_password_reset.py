"""
Password reset (SPEC-identity R1/R2, task M0-4). Real routers, service and
database (create_all); Redis and Celery are faked.
"""
import re
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_redis
from app.core.security import create_access_token, create_refresh_token, hash_password
from app.main import create_app
from app.models import ActionToken, Notification, User
from app.workers import notification_tasks

from .queued_tasks import on_queued

OLD_PW = "OldPassw0rd"
NEW_PW = "NewPassw0rd"


class FakeRedis:
    def __init__(self):
        self.store = {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None, nx=False):
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    async def setex(self, key, ttl, value):
        self.store[key] = value
        return True

    async def incr(self, key):
        self.store[key] = int(self.store.get(key, 0)) + 1
        return self.store[key]

    async def expire(self, key, ttl):
        return True


@pytest.fixture
def queued(monkeypatch):
    """Emails queued after commit, as {to, subject, text, html} dicts."""
    calls = []
    on_queued(
        monkeypatch,
        notification_tasks.send_notification_email,
        lambda _id, email: calls.append(email),
    )
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.org")
    return calls


@pytest.fixture
async def client(db_session, queued):
    app = create_app()
    redis = FakeRedis()

    async def _db():
        yield db_session
        await db_session.commit()

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_redis] = lambda: redis
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


async def make_user(db, email="ada@example.org", active=True):
    user = User(
        email=email,
        hashed_password=hash_password(OLD_PW),
        full_name="Ada",
        is_active=active,
    )
    db.add(user)
    await db.commit()
    return user


def reset_emails(queued):
    return [m for m in queued if "reset-password?token=" in m["text"]]


def token_from(mail):
    return re.search(r"reset-password\?token=([A-Za-z0-9_\-]+)", mail["text"]).group(1)


async def request_reset(client, email):
    return await client.post("/auth/password-reset/request", json={"email": email})


async def confirm(client, token, password=NEW_PW):
    return await client.post(
        "/auth/password-reset/confirm", json={"token": token, "new_password": password}
    )


# ── Request ───────────────────────────────────────────────────────────────


async def test_request_response_is_identical_for_unknown_inactive_and_valid(
    client, db_session, queued
):
    await make_user(db_session)
    await make_user(db_session, "gone@example.org", active=False)

    responses = [
        await request_reset(client, e)
        for e in ("nobody@example.org", "gone@example.org", "ada@example.org")
    ]

    assert {r.status_code for r in responses} == {202}
    assert len({r.content for r in responses}) == 1
    mails = reset_emails(queued)
    assert [m["to"] for m in mails] == ["ada@example.org"]
    tokens = (await db_session.execute(select(ActionToken))).scalars().all()
    assert len(tokens) == 1
    assert tokens[0].purpose == "password_reset"
    assert timedelta(minutes=59) < tokens[0].expires_at - datetime.now(UTC) <= timedelta(hours=1)


async def test_request_matches_email_case_insensitively(client, db_session, queued):
    await make_user(db_session)
    assert (await request_reset(client, "Ada@Example.org")).status_code == 202
    assert len(reset_emails(queued)) == 1


async def test_stored_notification_never_holds_the_token(client, db_session, queued):
    await make_user(db_session)
    await request_reset(client, "ada@example.org")
    token = token_from(reset_emails(queued)[0])

    notes = (await db_session.execute(select(Notification))).scalars().all()
    assert len(notes) == 1
    assert token not in notes[0].body_text
    assert "[link]" in notes[0].body_text


async def test_at_most_three_reset_emails_per_address_per_hour(client, db_session, queued):
    await make_user(db_session)
    responses = [await request_reset(client, "ada@example.org") for _ in range(4)]

    assert [r.status_code for r in responses] == [202] * 4
    assert len({r.content for r in responses}) == 1
    assert len(reset_emails(queued)) == 3


async def test_request_is_rate_limited_per_ip(client):
    codes = [
        (await request_reset(client, f"n{i}@example.org")).status_code for i in range(6)
    ]
    assert codes == [202] * 5 + [429]


# ── Confirm ───────────────────────────────────────────────────────────────


async def test_full_flow_sets_password_and_old_one_stops_working(client, db_session, queued):
    user = await make_user(db_session)
    await request_reset(client, "ada@example.org")

    r = await confirm(client, token_from(reset_emails(queued)[0]))
    assert r.status_code == 204

    old = await client.post("/auth/login", json={"email": "ada@example.org", "password": OLD_PW})
    new = await client.post("/auth/login", json={"email": "ada@example.org", "password": NEW_PW})
    assert old.status_code == 401
    assert new.status_code == 200

    await db_session.refresh(user)
    assert user.is_verified is True
    assert user.tokens_valid_after is not None
    changed = [m for m in queued if m["subject"] != reset_emails(queued)[0]["subject"]]
    assert [m["to"] for m in changed] == ["ada@example.org"]
    assert "reset-password?token=" not in changed[0]["text"]


async def test_link_works_once(client, db_session, queued):
    await make_user(db_session)
    await request_reset(client, "ada@example.org")
    token = token_from(reset_emails(queued)[0])

    assert (await confirm(client, token)).status_code == 204
    again = await confirm(client, token, "OtherPassw0rd")
    unknown = await confirm(client, "not-a-real-token")

    assert again.status_code == unknown.status_code == 400
    assert again.content == unknown.content
    assert again.json()["detail"]["type"].endswith("/invalid-or-expired-link")


async def test_expired_link_fails_and_keeps_the_password(client, db_session, queued):
    await make_user(db_session)
    await request_reset(client, "ada@example.org")
    await db_session.execute(
        update(ActionToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db_session.commit()

    assert (await confirm(client, token_from(reset_emails(queued)[0]))).status_code == 400
    old = await client.post("/auth/login", json={"email": "ada@example.org", "password": OLD_PW})
    assert old.status_code == 200


async def test_newer_request_revokes_the_older_link(client, db_session, queued):
    await make_user(db_session)
    await request_reset(client, "ada@example.org")
    await request_reset(client, "ada@example.org")
    first, second = (token_from(m) for m in reset_emails(queued))

    assert (await confirm(client, first)).status_code == 400
    assert (await confirm(client, second)).status_code == 204


async def test_weak_password_is_rejected_without_using_the_link(client, db_session, queued):
    await make_user(db_session)
    await request_reset(client, "ada@example.org")
    token = token_from(reset_emails(queued)[0])

    assert (await confirm(client, token, "weak")).status_code == 422
    assert (await confirm(client, token)).status_code == 204


async def test_link_for_a_since_deactivated_user_fails(client, db_session, queued):
    user = await make_user(db_session)
    await request_reset(client, "ada@example.org")
    user.is_active = False
    await db_session.commit()

    assert (await confirm(client, token_from(reset_emails(queued)[0]))).status_code == 400


async def test_confirm_is_rate_limited_per_ip(client):
    codes = [(await confirm(client, f"bad-{i}")).status_code for i in range(6)]
    assert codes == [400] * 5 + [429]


# ── Sign out everywhere (R1 tokens_valid_after) ───────────────────────────


async def test_reset_revokes_existing_refresh_and_access_tokens(client, db_session, queued):
    user = await make_user(db_session)
    old_refresh = create_refresh_token(str(user.id))
    old_access = create_access_token(str(user.id))
    assert (await client.get("/auth/me", cookies={"access_token": old_access})).status_code == 200

    await request_reset(client, "ada@example.org")
    await confirm(client, token_from(reset_emails(queued)[0]))

    me = await client.get("/auth/me", cookies={"access_token": old_access})
    refreshed = await client.post("/auth/refresh", cookies={"refresh_token": old_refresh})
    assert me.status_code == 401
    assert refreshed.status_code == 401


async def test_tokens_issued_after_the_cutoff_still_work(client, db_session):
    user = await make_user(db_session)
    # iat has one-second resolution; same-second tokens are rejected on
    # purpose, so the cutoff here is clearly in the past.
    user.tokens_valid_after = datetime.now(UTC) - timedelta(seconds=2)
    await db_session.commit()

    access = create_access_token(str(user.id))
    refresh = create_refresh_token(str(user.id))
    assert (await client.get("/auth/me", cookies={"access_token": access})).status_code == 200
    assert (
        await client.post("/auth/refresh", cookies={"refresh_token": refresh})
    ).status_code == 200
