"""
notifications and action_tokens tables (SPEC-notifications R2), on a database
built by Alembic, so the migration itself is tested. Shares acnetwork_migtest
with test_membership_migration.
"""
import uuid

import psycopg2
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core.config import settings
from app.models import ActionToken, Notification

from .conftest import _PG_HOST, _PG_PASS, _PG_PORT, _PG_USER
from .test_membership_migration import DB_NAME, _connect, _journal, _user
from .test_migrations import API_ROOT

BEFORE = "b7e2d9a41c06"  # head before the notifications migration


@pytest.fixture
def cfg_cur(monkeypatch):
    """A fresh database, migrated to head. Yields (alembic config, cursor)."""
    admin = _connect("acnetwork")
    with admin.cursor() as cur:
        cur.execute(f'DROP DATABASE IF EXISTS "{DB_NAME}" WITH (FORCE)')
        cur.execute(f'CREATE DATABASE "{DB_NAME}"')
    admin.close()

    monkeypatch.setattr(
        settings,
        "database_url",
        f"postgresql+asyncpg://{_PG_USER}:{_PG_PASS}@{_PG_HOST}:{_PG_PORT}/{DB_NAME}",
    )
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    command.upgrade(cfg, "head")

    conn = _connect(DB_NAME)
    yield cfg, conn.cursor()
    conn.close()


def _notification(cur, user_id=None, journal_id=None, status="PENDING"):
    nid = uuid.uuid4()
    cur.execute(
        "INSERT INTO notifications"
        " (id, user_id, recipient_email, type, journal_id, subject, body_text, email_status)"
        " VALUES (%s, %s, 'r@example.org', 'system.test_email', %s, 'S', 'B', %s)",
        (str(nid), user_id and str(user_id), journal_id and str(journal_id), status),
    )
    return nid


def _token(cur, token_hash="a" * 64):
    cur.execute(
        "INSERT INTO action_tokens"
        " (id, token_hash, purpose, subject_id, email, expires_at)"
        " VALUES (%s, %s, 'review_invitation', %s, 'r@example.org', now() + interval '1 day')",
        (str(uuid.uuid4()), token_hash, str(uuid.uuid4())),
    )


def _exists(cur, kind, name):
    sql = {
        "table": "SELECT 1 FROM pg_tables WHERE tablename = %s",
        "type": "SELECT 1 FROM pg_type WHERE typname = %s",
    }[kind]
    cur.execute(sql, (name,))
    return cur.fetchone() is not None


def test_single_alembic_head():
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1


def test_notification_defaults_and_email_status_enum(cfg_cur):
    _, cur = cfg_cur
    nid = _notification(cur)
    cur.execute(
        "SELECT email_attempts, read_at, sent_at, created_at FROM notifications WHERE id = %s",
        (str(nid),),
    )
    attempts, read_at, sent_at, created_at = cur.fetchone()
    assert (attempts, read_at, sent_at) == (0, None, None)
    assert created_at is not None

    for status in ("SENT", "FAILED", "SKIPPED"):
        _notification(cur, status=status)
    with pytest.raises(psycopg2.errors.InvalidTextRepresentation):
        _notification(cur, status="BOUNCED")


def test_bell_index(cfg_cur):
    _, cur = cfg_cur
    cur.execute("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_notifications_bell'")
    (indexdef,) = cur.fetchone()
    assert "(user_id, read_at, created_at DESC)" in indexdef


def test_notification_foreign_keys(cfg_cur):
    _, cur = cfg_cur
    user = _user(cur, "u@example.org")
    journal = _journal(cur)
    kept = _notification(cur, user_id=None, journal_id=journal)
    _notification(cur, user_id=user)

    cur.execute("DELETE FROM journals WHERE id = %s", (str(journal),))
    cur.execute("SELECT journal_id FROM notifications WHERE id = %s", (str(kept),))
    assert cur.fetchone() == (None,)

    cur.execute("DELETE FROM users WHERE id = %s", (str(user),))
    cur.execute("SELECT id FROM notifications")
    assert [uuid.UUID(str(r[0])) for r in cur.fetchall()] == [kept]


def test_token_hash_is_unique(cfg_cur):
    _, cur = cfg_cur
    _token(cur)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _token(cur)


def test_downgrade_drops_tables_and_enum(cfg_cur):
    cfg, cur = cfg_cur
    command.downgrade(cfg, BEFORE)
    assert not _exists(cur, "table", "notifications")
    assert not _exists(cur, "table", "action_tokens")
    assert not _exists(cur, "type", "email_status_enum")
    # And back up again cleanly.
    command.upgrade(cfg, "head")
    assert _exists(cur, "table", "notifications")


def test_models_declare_the_same_index_and_constraint():
    """create_all-built test databases must match migrated ones."""
    assert "ix_notifications_bell" in {i.name for i in Notification.__table__.indexes}
    assert "uq_action_tokens_token_hash" in {
        c.name for c in ActionToken.__table__.constraints
    }
