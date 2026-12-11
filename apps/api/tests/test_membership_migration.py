"""
journal_memberships constraints (SPEC-journal-access R1), on a database
built by Alembic — not create_all — so the migration itself is tested.

Uses its own database (acnetwork_migtest) because it migrates up and down;
the create_all-based tests share acnetwork_test.
"""
import uuid

import psycopg2
import pytest
from alembic import command
from alembic.config import Config
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT

from app.core.config import settings
from app.models.journal_membership import JournalMembership

from .conftest import _PG_HOST, _PG_PASS, _PG_PORT, _PG_USER
from .test_migrations import API_ROOT

DB_NAME = "acnetwork_migtest"
BEFORE = "a3c9e1b7d4f2"  # head before the constraints migration

ROLE_ROWS = """
    INSERT INTO journal_memberships (id, user_id, journal_id, role)
    VALUES (%s, %s, %s, %s)
"""


def _connect(dbname):
    conn = psycopg2.connect(
        host=_PG_HOST, port=_PG_PORT, user=_PG_USER, password=_PG_PASS, dbname=dbname
    )
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    return conn


@pytest.fixture
def migtest_db(monkeypatch):
    """A fresh database, migrated to BEFORE. Yields (alembic config, cursor)."""
    admin = _connect("acnetwork")
    with admin.cursor() as cur:
        cur.execute(f'DROP DATABASE IF EXISTS "{DB_NAME}" WITH (FORCE)')
        cur.execute(f'CREATE DATABASE "{DB_NAME}"')
    admin.close()

    # env.py reads the URL from settings at run time.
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


def _user(cur, email):
    uid = uuid.uuid4()
    cur.execute(
        "INSERT INTO users (id, email, hashed_password, full_name, is_verified, is_active)"
        " VALUES (%s, %s, 'x', 'U', false, true)",
        (str(uid), email),
    )
    return uid


def _journal(cur):
    jid = uuid.uuid4()
    cur.execute("INSERT INTO journals (id, name) VALUES (%s, 'J')", (str(jid),))
    return jid


def _member(cur, user_id, journal_id, role):
    mid = uuid.uuid4()
    cur.execute(
        ROLE_ROWS,
        (str(mid), str(user_id), str(journal_id) if journal_id else None, role),
    )
    return mid


def _ids(cur):
    cur.execute("SELECT id FROM journal_memberships")
    return {uuid.UUID(str(r[0])) for r in cur.fetchall()}


def test_upgrade_removes_invalid_rows_and_keeps_valid_ones(migtest_db, capsys):
    cfg, cur = migtest_db
    alice = _user(cur, "alice@example.org")
    bob = _user(cur, "bob@example.org")
    journal = _journal(cur)

    admin = _member(cur, alice, None, "SUPER_ADMIN")
    editor = _member(cur, bob, journal, "EDITOR_IN_CHIEF")
    orphan = _member(cur, bob, uuid.uuid4(), "REVIEWER")  # journal never existed
    _member(cur, bob, None, "AUTHOR")  # only SUPER_ADMIN may be platform-wide
    _member(cur, alice, journal, "SUPER_ADMIN")
    _member(cur, alice, None, "SUPER_ADMIN")  # duplicate
    _member(cur, bob, journal, "EDITOR_IN_CHIEF")  # duplicate
    # Make the originals the oldest rows, so the duplicates are the ones dropped.
    cur.execute(
        "UPDATE journal_memberships SET created_at = now() - interval '1 day' WHERE id IN (%s, %s)",
        (str(admin), str(editor)),
    )

    command.upgrade(cfg, "head")

    assert _ids(cur) == {admin, editor}
    assert orphan not in _ids(cur)
    out = capsys.readouterr().out
    assert "1 orphan" in out
    assert "2 invalid" in out  # unscoped AUTHOR + journal-scoped SUPER_ADMIN
    assert "2 duplicate" in out


@pytest.mark.parametrize(
    ("journal", "role"),
    [
        (True, "SUPER_ADMIN"),  # SUPER_ADMIN is platform-wide only
        (False, "EDITOR_IN_CHIEF"),  # every other role needs a journal
        (False, "AUTHOR"),
    ],
)
def test_check_constraint_after_upgrade(migtest_db, journal, role):
    cfg, cur = migtest_db
    command.upgrade(cfg, "head")
    user = _user(cur, "u@example.org")
    jid = _journal(cur) if journal else None
    with pytest.raises(psycopg2.errors.CheckViolation):
        _member(cur, user, jid, role)


def test_unique_and_foreign_key_after_upgrade(migtest_db):
    cfg, cur = migtest_db
    command.upgrade(cfg, "head")
    user = _user(cur, "u@example.org")
    journal = _journal(cur)

    _member(cur, user, journal, "ASSOCIATE_EDITOR")
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _member(cur, user, journal, "ASSOCIATE_EDITOR")

    _member(cur, user, None, "SUPER_ADMIN")
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _member(cur, user, None, "SUPER_ADMIN")

    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        _member(cur, user, uuid.uuid4(), "REVIEWER")

    # Deleting a journal removes its memberships but not platform roles.
    cur.execute("DELETE FROM journals WHERE id = %s", (str(journal),))
    cur.execute("SELECT role FROM journal_memberships")
    assert [r[0] for r in cur.fetchall()] == ["SUPER_ADMIN"]


def test_added_by_survives_adder_deletion(migtest_db):
    cfg, cur = migtest_db
    command.upgrade(cfg, "head")
    adder = _user(cur, "adder@example.org")
    user = _user(cur, "u@example.org")
    journal = _journal(cur)
    mid = uuid.uuid4()
    cur.execute(
        "INSERT INTO journal_memberships (id, user_id, journal_id, role, added_by_id)"
        " VALUES (%s, %s, %s, 'REVIEWER', %s)",
        (str(mid), str(user), str(journal), str(adder)),
    )
    cur.execute("DELETE FROM users WHERE id = %s", (str(adder),))
    cur.execute("SELECT added_by_id FROM journal_memberships WHERE id = %s", (str(mid),))
    assert cur.fetchone() == (None,)


def test_downgrade_removes_constraints(migtest_db):
    cfg, cur = migtest_db
    command.upgrade(cfg, "head")
    command.downgrade(cfg, BEFORE)
    user = _user(cur, "u@example.org")
    # Accepted again once the CHECK and FK are gone.
    _member(cur, user, None, "AUTHOR")
    _member(cur, user, uuid.uuid4(), "REVIEWER")


def test_model_declares_the_same_constraints():
    """create_all-built test databases must enforce what the migration enforces."""
    table = JournalMembership.__table__
    names = {c.name for c in table.constraints} | {i.name for i in table.indexes}
    assert {
        "ck_journal_memberships_platform_role",
        "fk_journal_memberships_journal_id",
        "fk_journal_memberships_added_by_id",
        "uq_journal_memberships_journal_role",
        "uq_journal_memberships_platform_role",
    } <= names
