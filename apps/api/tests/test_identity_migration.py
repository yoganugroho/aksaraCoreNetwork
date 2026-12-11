"""
identity part 2 migration (SPEC-identity R3, R4; task I1): the unique index
on users.orcid_id, and existing accounts counted as verified (decided
2026-11-12). Runs on a database built by Alembic and seeded before the
upgrade. Shares acnetwork_migtest with the other migration tests.
"""

import psycopg2
import pytest

from alembic import command
from alembic.config import Config
from app.core.config import settings

from .conftest import _PG_HOST, _PG_PASS, _PG_PORT, _PG_USER
from .test_membership_migration import DB_NAME, _connect, _user
from .test_migrations import API_ROOT

BEFORE = "d2f7a9c4b815"  # head before the identity migration


@pytest.fixture
def before(monkeypatch):
    """A fresh database migrated to BEFORE. Yields (alembic config, cursor)."""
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
    command.upgrade(cfg, BEFORE)

    conn = _connect(DB_NAME)
    yield cfg, conn.cursor()
    conn.close()


def _set_orcid(cur, user, orcid):
    cur.execute("UPDATE users SET orcid_id = %s WHERE id = %s", (orcid, str(user)))


def test_existing_accounts_become_verified(before, capsys):
    cfg, cur = before
    a = _user(cur, "a@example.org")
    _user(cur, "b@example.org")
    cur.execute("UPDATE users SET is_verified = true WHERE id = %s", (str(a),))

    command.upgrade(cfg, "head")

    cur.execute("SELECT count(*) FROM users WHERE NOT is_verified")
    assert cur.fetchone() == (0,)
    assert (
        "identity: 1 of 2 existing accounts marked verified" in capsys.readouterr().out
    )
    # New accounts still start unverified.
    c = _user(cur, "c@example.org")
    cur.execute("SELECT is_verified FROM users WHERE id = %s", (str(c),))
    assert cur.fetchone() == (False,)


def test_an_orcid_id_belongs_to_one_account(before):
    cfg, cur = before
    a, b = _user(cur, "a@example.org"), _user(cur, "b@example.org")
    command.upgrade(cfg, "head")

    _set_orcid(cur, a, "0000-0002-1825-0097")
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _set_orcid(cur, b, "0000-0002-1825-0097")
    # Any number of accounts can have none.
    _user(cur, "c@example.org")
    cur.execute("SELECT count(*) FROM users WHERE orcid_id IS NULL")
    assert cur.fetchone() == (2,)


def test_duplicate_orcid_ids_stop_the_migration(before):
    cfg, cur = before
    a, b = _user(cur, "a@example.org"), _user(cur, "b@example.org")
    _set_orcid(cur, a, "0000-0002-1825-0097")
    _set_orcid(cur, b, "0000-0002-1825-0097")

    with pytest.raises(Exception, match="share an ORCID iD"):
        command.upgrade(cfg, "head")
    # Nothing was changed.
    cur.execute("SELECT count(*) FROM users WHERE is_verified")
    assert cur.fetchone() == (0,)


def test_downgrade_and_upgrade_again(before):
    cfg, cur = before
    a = _user(cur, "a@example.org")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, BEFORE)

    cur.execute("SELECT 1 FROM pg_indexes WHERE indexname = 'ix_users_orcid_id'")
    assert cur.fetchone() is None
    # The backfill isn't undone: who was verified before can't be known.
    cur.execute("SELECT is_verified FROM users WHERE id = %s", (str(a),))
    assert cur.fetchone() == (True,)
    command.upgrade(cfg, "head")
    cur.execute("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_users_orcid_id'")
    assert "UNIQUE" in cur.fetchone()[0]


def test_the_model_declares_the_index():
    from app.models import User

    (index,) = (i for i in User.__table__.indexes if i.name == "ix_users_orcid_id")
    assert index.unique and [c.name for c in index.columns] == ["orcid_id"]
