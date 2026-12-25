"""
conftest.py — pytest configuration.
Sets required env vars BEFORE any app imports so Settings() doesn't fail.
This file is loaded by pytest automatically before any test collection.

Test Database:
    Uses a dedicated PostgreSQL database (`acnetwork_test`) on the same
    Docker Compose Postgres instance used for development.
    Requires: `docker compose up -d postgres` (or `make infra`) to be running.

    The test DB is created automatically on first run via the `create_test_db`
    session-scoped fixture below (requested only by DB-backed tests).
"""
import os

import psycopg2
import pytest
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT

# ── MUST be set BEFORE any app.* imports ──────────────────────────────────
# These override any .env file found on the path.
_PG_USER = os.environ.get("TEST_DB_USER", "acnetwork")
_PG_PASS = os.environ.get("TEST_DB_PASSWORD", "acnetwork_secret")
_PG_HOST = os.environ.get("TEST_DB_HOST", "localhost")
_PG_PORT = os.environ.get("TEST_DB_PORT", "5434")  # host port in docker-compose.override.yml
# Override to run a second suite at the same time without sharing tables
_TEST_DB_NAME = os.environ.get("TEST_DB_NAME", "acnetwork_test")

os.environ["DATABASE_URL"] = (
    f"postgresql+asyncpg://{_PG_USER}:{_PG_PASS}@{_PG_HOST}:{_PG_PORT}/{_TEST_DB_NAME}"
)
os.environ["DATABASE_URL_SYNC"] = (
    f"postgresql+psycopg2://{_PG_USER}:{_PG_PASS}@{_PG_HOST}:{_PG_PORT}/{_TEST_DB_NAME}"
)
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production-use-atleast-32-chars"
os.environ["ENCRYPTION_KEY"] = "7Mdc1oBLRfIg57N-V5C894LKOLyKavcPI4T_xWPgGiE="
os.environ["REDIS_URL"] = "redis://localhost:6379/15"
os.environ["DEBUG"] = "true"
# The test client talks plain http://test, which drops Secure cookies
os.environ["COOKIE_SECURE"] = "false"


# ── Every module's event types and handlers, before any test copies them ───
@pytest.fixture(scope="session", autouse=True)
def event_modules():
    """Tests that change the event registry copy it and put it back; loading
    the modules inside one of them would leave the real one without them."""
    from app.events import load_modules

    load_modules()


# ── Create test database if it doesn't exist (session-scoped, runs once) ───
@pytest.fixture(scope="session")
def create_test_db():
    """
    Ensures the `acnetwork_test` PostgreSQL database exists.
    Creates it if it doesn't. Runs once per test session.
    Requires the Docker Compose Postgres service to be running.

    Not autouse: only DB-backed tests (test_auth.py) request it, so the
    pure unit tests run without a database.
    """
    conn = psycopg2.connect(
        host=_PG_HOST,
        port=_PG_PORT,
        user=_PG_USER,
        password=_PG_PASS,
        dbname="acnetwork",  # connect to default DB to run CREATE DATABASE
    )
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (_TEST_DB_NAME,)
        )
        if not cur.fetchone():
            cur.execute(f'CREATE DATABASE "{_TEST_DB_NAME}"')
    conn.close()

    # Tests build tables from the models, not migrations, so nothing else
    # enables pgvector here; docker/init-pgvector.sql only covers `acnetwork`.
    conn = psycopg2.connect(
        host=_PG_HOST,
        port=_PG_PORT,
        user=_PG_USER,
        password=_PG_PASS,
        dbname=_TEST_DB_NAME,
    )
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    with conn.cursor() as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
    conn.close()


# ── Nothing is sent to a real Redis ─────────────────────────────────────────
@pytest.fixture(autouse=True)
def nothing_sent(monkeypatch):
    """Queued work stays in the database; tests that want it sent use
    queued_tasks.py or patch these again."""
    from app.workers.event_tasks import deliver_event
    from app.workers.queue_tasks import send_queued

    for task in (deliver_event, send_queued):
        monkeypatch.setattr(task, "apply_async", lambda *a, **k: None)


# ── Rate limiter isolation ──────────────────────────────────────────────────
@pytest.fixture(autouse=True)
def reset_rate_limiter():
    """
    Give every test an empty rate-limit bucket.

    slowapi's limiter is a module-level singleton with in-memory storage keyed
    by client IP, and every ASGITransport request comes from the same address.
    Without a reset, hits from earlier tests count against later ones, so e.g.
    the 6th /auth/register or /auth/login in a run gets 429 (limit 5/minute).
    """
    from app.core.dependencies import limiter

    limiter.reset()
    yield
    limiter.reset()


# ── Shared create_all database session (opt-in) ────────────────────────────
@pytest.fixture
async def db_session(create_test_db):
    """
    A session on acnetwork_test with every model table created, dropped
    again afterwards. For tests that need real queries and constraints.
    """
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.models import Base

    engine = create_async_engine(os.environ["DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()
