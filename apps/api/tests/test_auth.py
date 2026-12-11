"""
Auth endpoint tests — POST /auth/register, /login, /refresh, /logout, GET /auth/me.
Uses httpx.AsyncClient with ASGITransport (no live server needed).
Redis is mocked with fakeredis.
"""

from __future__ import annotations

import os
from unittest.mock import AsyncMock

# NOTE: conftest.py sets env vars before this module is imported.
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import Base

# ---------------------------------------------------------------------------
# Test database (PostgreSQL — same Docker Compose instance as dev)
# Credentials match conftest.py env var defaults.
# ---------------------------------------------------------------------------

TEST_DB_URL = os.environ["DATABASE_URL"]  # set by conftest.py from TEST_DB_* vars
test_engine = create_async_engine(TEST_DB_URL)
TestSession = async_sessionmaker(test_engine, expire_on_commit=False)


async def override_get_db():
    async with TestSession() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# ---------------------------------------------------------------------------
# Redis mock — avoids needing a live Redis server for unit tests
# ---------------------------------------------------------------------------


def make_redis_mock():
    """Return a mock that behaves like aioredis.Redis for blacklist operations."""
    mock = AsyncMock()
    mock.get.return_value = None  # Not blacklisted
    mock.setex.return_value = True  # Always succeeds
    mock.set.return_value = True  # SET NX claim succeeds
    mock.delete.return_value = 1
    return mock


# ---------------------------------------------------------------------------
# App setup (import after env vars are set)
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture(autouse=True)
async def setup_db(create_test_db):
    """Create tables before each test, drop after."""
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await test_engine.dispose()


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    from app.core.database import get_db
    from app.core.dependencies import get_redis
    from app.main import app

    redis_mock = make_redis_mock()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_redis] = lambda: redis_mock

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_health(client: AsyncClient):
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


# ---------------------------------------------------------------------------
# Register
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_register_success(client: AsyncClient):
    resp = await client.post(
        "/auth/register",
        json={
            "email": "test@example.com",
            "full_name": "Test User",
            "password": "SecurePassword123",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["email"] == "test@example.com"
    assert data["full_name"] == "Test User"
    assert "hashed_password" not in data


@pytest.mark.asyncio
async def test_register_duplicate_email(client: AsyncClient):
    payload = {
        "email": "dup@example.com",
        "full_name": "Dup",
        "password": "Password123",
    }
    r1 = await client.post("/auth/register", json=payload)
    assert r1.status_code == 201
    r2 = await client.post("/auth/register", json=payload)
    assert r2.status_code == 409


@pytest.mark.asyncio
async def test_register_invalid_email(client: AsyncClient):
    resp = await client.post(
        "/auth/register",
        json={"email": "not-an-email", "full_name": "X", "password": "password123"},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_register_short_password(client: AsyncClient):
    resp = await client.post(
        "/auth/register",
        json={"email": "short@example.com", "full_name": "Short", "password": "Abc1"},
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_login_success(client: AsyncClient):
    await client.post(
        "/auth/register",
        json={
            "email": "login@example.com",
            "full_name": "Login User",
            "password": "Password123",
        },
    )
    resp = await client.post(
        "/auth/login",
        json={"email": "login@example.com", "password": "Password123"},
    )
    assert resp.status_code == 200
    assert resp.json()["message"] == "Login successful"
    # httpOnly cookies should be set
    assert "access_token" in resp.cookies
    assert "refresh_token" in resp.cookies


@pytest.mark.asyncio
async def test_session_cookies_are_secure_even_with_debug_on(
    client: AsyncClient, monkeypatch
):
    """Security review M2: DEBUG (on in these tests) must not drop Secure."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "cookie_secure", True)
    await client.post(
        "/auth/register",
        json={
            "email": "secure@example.com",
            "full_name": "S",
            "password": "Password123",
        },
    )
    resp = await client.post(
        "/auth/login",
        json={"email": "secure@example.com", "password": "Password123"},
    )
    set_cookies = resp.headers.get_list("set-cookie")
    assert settings.debug is True
    assert len(set_cookies) == 2
    assert all("; Secure" in c for c in set_cookies)


@pytest.mark.asyncio
async def test_login_wrong_password(client: AsyncClient):
    await client.post(
        "/auth/register",
        json={
            "email": "wrong@example.com",
            "full_name": "Wrong",
            "password": "Correctpass1",
        },
    )
    resp = await client.post(
        "/auth/login",
        json={"email": "wrong@example.com", "password": "wrongpass"},
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_login_unknown_email(client: AsyncClient):
    resp = await client.post(
        "/auth/login",
        json={"email": "nobody@example.com", "password": "any"},
    )
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# /auth/me
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_me_authenticated(client: AsyncClient):
    reg = await client.post(
        "/auth/register",
        json={
            "email": "me@example.com",
            "full_name": "Me User",
            "password": "Password123",
        },
    )
    assert reg.status_code == 201
    login = await client.post(
        "/auth/login", json={"email": "me@example.com", "password": "Password123"}
    )
    assert login.status_code == 200
    resp = await client.get("/auth/me")
    assert resp.status_code == 200
    data = resp.json()
    assert data["email"] == "me@example.com"
    assert data["full_name"] == "Me User"


@pytest.mark.asyncio
async def test_me_unauthenticated(client: AsyncClient):
    resp = await client.get("/auth/me")
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Logout
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_logout_clears_session(client: AsyncClient):
    await client.post(
        "/auth/register",
        json={
            "email": "logout@example.com",
            "full_name": "Logout User",
            "password": "Password123",
        },
    )
    await client.post(
        "/auth/login",
        json={"email": "logout@example.com", "password": "Password123"},
    )

    resp = await client.post("/auth/logout")
    assert resp.status_code == 200
    assert resp.json()["message"] == "Logged out successfully"
