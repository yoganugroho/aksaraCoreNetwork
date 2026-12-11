"""
Email verification (SPEC-identity R3; task I2). Real routers, service and
database (create_all); Redis and Celery are faked as in the reset tests.
"""

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.core.security import create_access_token, create_refresh_token
from app.models import ActionToken, Notification, User

from .test_password_reset import OLD_PW, client, make_user, queued  # noqa: F401

NEW_USER = {
    "email": "Grace@Example.org",
    "password": "Passw0rdGood",
    "full_name": "Grace",
}


def verify_emails(queued):
    return [m for m in queued if "verify-email?token=" in m["text"]]


def token_from(mail):
    return re.search(r"verify-email\?token=([A-Za-z0-9_\-]+)", mail["text"]).group(1)


async def register(client, **fields):
    return await client.post("/auth/register", json={**NEW_USER, **fields})


async def verify(client, token):
    return await client.post("/auth/verify-email", json={"token": token})


async def resend(client, user):
    return await client.post(
        "/auth/verify-email/resend",
        cookies={"access_token": create_access_token(str(user.id))},
    )


async def _user(db, email="grace@example.org"):
    return (await db.execute(select(User).where(User.email == email))).scalar_one()


# ── Registration sends the link ───────────────────────────────────────────


async def test_registering_emails_a_verification_link(client, db_session, queued):
    r = await register(client)
    assert r.status_code == 201
    assert r.json()["is_verified"] is False

    (mail,) = verify_emails(queued)
    assert mail["to"] == "grace@example.org"
    token = token_from(mail)

    (row,) = (await db_session.execute(select(ActionToken))).scalars().all()
    assert row.purpose == "email_verification"
    assert (
        timedelta(hours=47) < row.expires_at - datetime.now(UTC) <= timedelta(hours=48)
    )

    # The stored copy of the email carries [link], never the token.
    (note,) = (await db_session.execute(select(Notification))).scalars().all()
    assert note.type == "identity.email_verification"
    assert token not in note.body_text and "[link]" in note.body_text


async def test_following_the_link_verifies_the_account(client, db_session, queued):
    await register(client)
    r = await verify(client, token_from(verify_emails(queued)[0]))
    assert r.status_code == 204
    user = await _user(db_session)
    await db_session.refresh(user)
    assert user.is_verified is True


async def test_a_bad_link_is_the_generic_400_and_changes_nothing(
    client, db_session, queued
):
    await register(client)
    token = token_from(verify_emails(queued)[0])
    used = await verify(client, token)
    assert used.status_code == 204

    user = await _user(db_session)
    user.is_verified = False  # so a second redeem would show
    await db_session.commit()

    expired = await register(client, email="late@example.org")
    assert expired.status_code == 201
    late = token_from(verify_emails(queued)[1])
    await db_session.execute(
        update(ActionToken)
        .where(ActionToken.email == "late@example.org")
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db_session.commit()

    for bad in (token, late, "never-issued"):
        r = await verify(client, bad)
        assert r.status_code == 400
        assert r.json()["detail"]["type"].endswith("/invalid-or-expired-link")
    for email in ("grace@example.org", "late@example.org"):
        u = await _user(db_session, email)
        await db_session.refresh(u)
        assert u.is_verified is False


async def test_a_reset_token_doesnt_verify(client, db_session, queued):
    user = await make_user(db_session)
    await client.post("/auth/password-reset/request", json={"email": user.email})
    reset = re.search(r"token=([A-Za-z0-9_\-]+)", queued[-1]["text"]).group(1)
    assert (await verify(client, reset)).status_code == 400


# ── Resend ────────────────────────────────────────────────────────────────


async def test_resend_revokes_the_earlier_link(client, db_session, queued):
    await register(client)
    first = token_from(verify_emails(queued)[0])
    user = await _user(db_session)

    assert (await resend(client, user)).status_code == 204
    second = token_from(verify_emails(queued)[1])

    assert (await verify(client, first)).status_code == 400
    assert (await verify(client, second)).status_code == 204


async def test_resend_needs_a_signed_in_user(client):
    r = await client.post("/auth/verify-email/resend")
    assert r.status_code == 401


async def test_resend_for_a_verified_user_sends_nothing(client, db_session, queued):
    user = await make_user(db_session)
    user.is_verified = True
    await db_session.commit()
    assert (await resend(client, user)).status_code == 204
    assert verify_emails(queued) == []


async def test_the_fourth_resend_in_an_hour_sends_nothing(client, db_session, queued):
    user = await make_user(db_session)  # not verified, no link yet
    codes = [(await resend(client, user)).status_code for _ in range(4)]
    assert codes == [204] * 4
    assert len(verify_emails(queued)) == 3


async def test_resend_is_rate_limited_per_ip(client, db_session):
    users = [await make_user(db_session, f"u{i}@example.org") for i in range(6)]
    codes = [(await resend(client, u)).status_code for u in users]
    assert codes == [204] * 5 + [429]


# ── Unverified accounts work as before ────────────────────────────────────


async def test_an_unverified_user_can_sign_in_and_refresh(client, db_session):
    user = await make_user(db_session)
    assert user.is_verified is False
    login = await client.post(
        "/auth/login", json={"email": user.email, "password": OLD_PW}
    )
    assert login.status_code == 200
    me = await client.get(
        "/auth/me", cookies={"access_token": create_access_token(str(user.id))}
    )
    assert me.status_code == 200 and me.json()["is_verified"] is False
    refreshed = await client.post(
        "/auth/refresh", cookies={"refresh_token": create_refresh_token(str(user.id))}
    )
    assert refreshed.status_code == 200


# ── require_verified_email (task I3) ──────────────────────────────────────


async def test_the_gate_lets_only_verified_users_through(db_session):
    from fastapi import Depends
    from httpx import ASGITransport, AsyncClient

    from app.core.database import get_db
    from app.core.dependencies import require_verified_email
    from app.main import create_app

    app = create_app()

    # Stands in for the routes that will use it (submissions M1-8, peer-review).
    @app.post("/test-only/needs-verified-email")
    async def needs_verified(user=Depends(require_verified_email)):
        return {"id": str(user.id)}

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    unverified = await make_user(db_session, "new@example.org")
    verified = await make_user(db_session, "old@example.org")
    verified.is_verified = True
    await db_session.commit()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:

        async def call(user):
            return await ac.post(
                "/test-only/needs-verified-email",
                cookies={"access_token": create_access_token(str(user.id))},
            )

        refused = await call(unverified)
        assert refused.status_code == 403
        problem = refused.json()["detail"]
        assert problem["type"] == "https://aksara.science/errors/email-not-verified"
        assert problem["status"] == 403

        allowed = await call(verified)
        assert allowed.status_code == 200
        assert allowed.json() == {"id": str(verified.id)}

        # Signed out is still 401, not 403.
        assert (await ac.post("/test-only/needs-verified-email")).status_code == 401
