"""
The pool connector's tables and the two peer-review columns (task PC1), on a
database built by Alembic. Shares acnetwork_migtest with the other migration
tests.
"""

import uuid
from datetime import UTC, datetime

import psycopg2
import pytest

from alembic import command
from alembic.config import Config
from app.core.config import settings

from .conftest import _PG_HOST, _PG_PASS, _PG_PORT, _PG_USER
from .test_membership_migration import DB_NAME, _connect, _journal, _user
from .test_migrations import API_ROOT
from .test_notifications_migration import _exists
from .test_peer_review_schema import World, _assignment, _review, _round

BEFORE = "d5a9e3f1c720"  # head before the pool connector migration
NOW = datetime.now(UTC)
TABLES = ("pool_settings", "journal_pool_connections", "pool_jobs", "pool_events_seen")


@pytest.fixture
def world(monkeypatch):
    """A fresh database at head, with a manuscript under review."""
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
    w = World()
    w.cfg, w.cur = cfg, conn.cursor()
    author = _user(w.cur, "author@example.org")
    w.manuscript = uuid.uuid4()
    w.cur.execute(
        "INSERT INTO manuscripts (id, owner_id, journal_id, editorial_state, file_path,"
        " original_filename, status) VALUES (%s, %s, %s, 'UNDER_REVIEW', '', '',"
        " 'UPLOADED')",
        (str(w.manuscript), str(author), str(_journal(w.cur))),
    )
    w.version = uuid.uuid4()
    w.cur.execute(
        "INSERT INTO manuscript_versions (id, manuscript_id, number, submitted_at)"
        " VALUES (%s, %s, 1, now())",
        (str(w.version), str(w.manuscript)),
    )
    yield w
    conn.close()


def _column(cur, table, column):
    cur.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_name = %s"
        " AND column_name = %s",
        (table, column),
    )
    return cur.fetchone() is not None


def _journal_of(w):
    w.cur.execute(
        "SELECT journal_id FROM manuscripts WHERE id = %s", (str(w.manuscript),)
    )
    return w.cur.fetchone()[0]


def _job(w, round_id, status="OPEN"):
    jid = uuid.uuid4()
    w.cur.execute(
        "INSERT INTO pool_jobs (id, journal_id, round_id, field, keywords, country,"
        " fee_cents, deadline_days, status) VALUES (%s, %s, %s, 'social_sciences',"
        " '[\"assessment\"]', 'ID', 2000, 21, %s)",
        (str(jid), _journal_of(w), str(round_id), status),
    )
    return jid


def test_the_tables_and_columns(world):
    for table in TABLES:
        assert _exists(world.cur, "table", table), table
    assert _column(world.cur, "review_assignments", "pool_job_id")
    assert _column(world.cur, "reviews", "replaced_by_id")


def test_settings_hold_one_row(world):
    world.cur.execute(
        "INSERT INTO pool_settings (id, arn_base_url) VALUES (1, 'https://arn.example')"
    )
    with pytest.raises(psycopg2.errors.CheckViolation):
        world.cur.execute(
            "INSERT INTO pool_settings (id, arn_base_url) VALUES (2, 'https://x.example')"
        )


def test_one_connection_per_journal(world):
    journal = _journal_of(world)
    insert = (
        "INSERT INTO journal_pool_connections (journal_id, key_encrypted,"
        " webhook_secret_encrypted, key_last4) VALUES (%s, 'k', 's', 'ab12')"
    )
    world.cur.execute(insert, (journal,))
    world.cur.execute(
        "SELECT status FROM journal_pool_connections WHERE journal_id = %s", (journal,)
    )
    assert world.cur.fetchone()[0] == "CONNECTED"
    with pytest.raises(psycopg2.errors.UniqueViolation):
        world.cur.execute(insert, (journal,))
    with pytest.raises(psycopg2.errors.CheckViolation):
        world.cur.execute(
            "UPDATE journal_pool_connections SET status = 'PAUSED' WHERE journal_id = %s",
            (journal,),
        )


def test_a_job_keeps_to_its_statuses_fee_and_deadline(world):
    round_id = _round(world)
    job = _job(world, round_id)
    for sql in (
        "UPDATE pool_jobs SET status = 'PAID' WHERE id = %s",
        "UPDATE pool_jobs SET fee_cents = 0 WHERE id = %s",
        "UPDATE pool_jobs SET deadline_days = 0 WHERE id = %s",
    ):
        with pytest.raises(psycopg2.errors.CheckViolation):
            world.cur.execute(sql, (str(job),))


def test_an_event_is_handled_once(world):
    journal = _journal_of(world)
    insert = (
        "INSERT INTO pool_events_seen (event_id, journal_id, type, handled_at)"
        " VALUES ('evt_1', %s, 'job.funded', now())"
    )
    world.cur.execute(insert, (journal,))
    with pytest.raises(psycopg2.errors.UniqueViolation):
        world.cur.execute(insert, (journal,))


def test_an_assignment_carries_its_pool_job(world):
    round_id = _round(world)
    job = _job(world, round_id)
    assignment = _assignment(world, round_id)
    world.cur.execute(
        "UPDATE review_assignments SET pool_job_id = %s WHERE id = %s",
        (str(job), str(assignment)),
    )
    # The job's row going (its round deleted, say) leaves the assignment
    world.cur.execute("DELETE FROM pool_jobs WHERE id = %s", (str(job),))
    world.cur.execute(
        "SELECT pool_job_id FROM review_assignments WHERE id = %s", (str(assignment),)
    )
    assert world.cur.fetchone()[0] is None


def test_a_review_can_point_to_its_replacement(world):
    round_id = _round(world)
    first = _assignment(world, round_id, email="a@example.org")
    second = _assignment(world, round_id, email="b@example.org")
    _review(world, first)
    _review(world, second)
    world.cur.execute(
        "UPDATE reviews SET replaced_by_id = (SELECT id FROM reviews WHERE assignment_id"
        " = %s) WHERE assignment_id = %s",
        (str(second), str(first)),
    )
    world.cur.execute(
        "SELECT replaced_by_id IS NOT NULL FROM reviews WHERE assignment_id = %s",
        (str(first),),
    )
    assert world.cur.fetchone()[0] is True


def test_downgrade_and_upgrade_again(world):
    command.downgrade(world.cfg, BEFORE)
    for table in TABLES:
        assert not _exists(world.cur, "table", table), table
    assert not _column(world.cur, "review_assignments", "pool_job_id")
    assert not _column(world.cur, "reviews", "replaced_by_id")
    command.upgrade(world.cfg, "head")
    for table in TABLES:
        assert _exists(world.cur, "table", table), table
    assert _column(world.cur, "reviews", "replaced_by_id")


def test_a_free_job_has_no_fee_and_its_own_statuses(world):
    """ARN contract 0.2.0 (migration e3b9d5a2c817)."""
    round_id = _round(world)
    job = _job(world, round_id)
    for sql in (
        "UPDATE pool_jobs SET free = true WHERE id = %s",  # still has a fee
        "UPDATE pool_jobs SET fee_cents = NULL WHERE id = %s",  # paid, no fee
    ):
        with pytest.raises(psycopg2.errors.CheckViolation):
            world.cur.execute(sql, (str(job),))
    world.cur.execute(
        "UPDATE pool_jobs SET free = true, fee_cents = NULL, language = 'id',"
        " status = 'AWAITING_ACCEPTANCE' WHERE id = %s",
        (str(job),),
    )
    world.cur.execute(
        "UPDATE pool_jobs SET status = 'ACCEPTED' WHERE id = %s", (str(job),)
    )


def test_free_jobs_downgrade_and_upgrade_again(world):
    round_id = _round(world)
    _job(world, round_id)
    command.downgrade(world.cfg, "c4f8e2a7d913")
    assert not _column(world.cur, "pool_jobs", "free")
    assert not _column(world.cur, "pool_jobs", "language")
    command.upgrade(world.cfg, "head")
    assert _column(world.cur, "pool_jobs", "acceptance_deadline")
