"""
Logout must revoke the refresh token, and a refresh token must be
redeemable only once even under concurrent refreshes. No DB, no Redis:
both are faked, and the user lookup is patched.
"""
import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.core.dependencies import get_redis, limiter
from app.core.security import create_refresh_token
from app.main import create_app
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.auth import TokenResponse
from app.services.auth_service import AuthService

USER = User(id=uuid.uuid4(), email="u@example.com", full_name="U", is_active=True)


class FakeRedis:
    """Dict-backed Redis; yields on each call so coroutines interleave."""

    def __init__(self):
        self.store = {}

    async def get(self, key):
        await asyncio.sleep(0)
        return self.store.get(key)

    async def setex(self, key, ttl, value):
        await asyncio.sleep(0)
        self.store[key] = value
        return True

    async def set(self, key, value, ex=None, nx=False):
        await asyncio.sleep(0)
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True


@pytest.fixture
def user_lookup(monkeypatch):
    async def by_email(self, email):
        return None

    async def by_id(self, user_id):
        return USER if user_id == USER.id else None

    monkeypatch.setattr(UserRepository, "get_by_email", by_email)
    monkeypatch.setattr(UserRepository, "get_by_id", by_id)


@pytest.fixture
def client(monkeypatch, user_lookup):
    async def fake_login(self, payload):
        return TokenResponse(
            access_token="access-1",
            refresh_token=create_refresh_token(str(USER.id)),
            expires_in=900,
        )

    monkeypatch.setattr(AuthService, "login", fake_login)
    monkeypatch.setattr(limiter, "enabled", False)
    redis = FakeRedis()
    app = create_app()
    app.dependency_overrides[get_db] = lambda: object()
    app.dependency_overrides[get_redis] = lambda: redis
    c = TestClient(app)
    c.redis = redis
    return c


def _login(client):
    resp = client.post("/auth/login", json={"email": "u@example.com", "password": "pw-123456789"})
    assert resp.status_code == 200, resp.text
    return client.cookies.get("refresh_token")


def test_logout_revokes_refresh_token(client):
    refresh_token = _login(client)
    assert refresh_token

    assert client.post("/auth/logout").status_code == 200
    assert f"blacklist:refresh:{refresh_token}" in client.redis.store

    # The stolen/leftover cookie can no longer mint new sessions.
    client.cookies.set("refresh_token", refresh_token)
    assert client.post("/auth/refresh").status_code == 401


def test_logout_revokes_refresh_token_without_access_token(client):
    refresh_token = _login(client)
    client.cookies.delete("access_token")
    client.post("/auth/logout")
    assert f"blacklist:refresh:{refresh_token}" in client.redis.store


def test_refresh_cookie_still_reaches_refresh_endpoint(client):
    old = _login(client)
    resp = client.post("/auth/refresh")
    assert resp.status_code == 200, resp.text
    assert client.cookies.get("refresh_token") not in (None, old)


def test_logout_clears_legacy_path_cookie(client):
    _login(client)
    resp = client.post("/auth/logout")
    cleared = [h for h in resp.headers.get_list("set-cookie") if h.startswith("refresh_token=")]
    assert any("Path=/auth/refresh" in h for h in cleared)
    assert any("Path=/auth;" in h or h.endswith("Path=/auth") for h in cleared)


def test_concurrent_refresh_redeems_token_once(user_lookup):
    redis = FakeRedis()
    token = create_refresh_token(str(USER.id))

    async def attempt():
        try:
            return await AuthService(object(), redis).refresh(token)
        except Exception as exc:  # HTTPException 401
            return exc

    async def race():
        return await asyncio.gather(attempt(), attempt())

    results = asyncio.run(race())
    successes = [r for r in results if isinstance(r, TokenResponse)]
    assert len(successes) == 1
