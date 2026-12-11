"""
The peer-review schema and catalog (SPEC-peer-review, task P1), on a
database built by Alembic. Shares acnetwork_migtest with the other migration
tests. The catalog tests need no database.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta

import psycopg2
import pytest

from alembic import command
from alembic.config import Config
from app.core.config import settings
from app.peer_review.catalog import QUESTIONS, RECOMMENDATIONS, REMINDERS

from .conftest import _PG_HOST, _PG_PASS, _PG_PORT, _PG_USER
from .test_membership_migration import DB_NAME, _connect, _journal, _user
from .test_migrations import API_ROOT
from .test_notifications_migration import _exists

BEFORE = "a8d3f6c2b519"  # head before the peer-review migration
NOW = datetime.now(UTC)


# ── Catalog (no database) ─────────────────────────────────────────────────


def test_recommendations_match_the_decision_types():
    assert [r.id for r in RECOMMENDATIONS] == [
        "ACCEPT",
        "MINOR_REVISION",
        "MAJOR_REVISION",
        "REJECT",
    ]


def test_the_rated_questions():
    assert [q.id for q in QUESTIONS] == [
        "originality",
        "soundness",
        "clarity",
        "significance",
    ]
    assert all(q.scale == 5 and q.text.endswith("?") for q in QUESTIONS)


def test_the_reminder_schedule_is_decision_7():
    assert REMINDERS.invitation_reminder_after == timedelta(days=3)
    assert REMINDERS.invitation_expires_after == timedelta(days=7)
    assert REMINDERS.review_reminder_before_due == timedelta(days=3)
    assert REMINDERS.overdue_every == timedelta(days=7)
    assert REMINDERS.review_reminders_cap == 3
    assert REMINDERS.editor_told_when_overdue_by == timedelta(days=7)


# ── Schema ────────────────────────────────────────────────────────────────


@pytest.fixture
def before(monkeypatch):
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


class World:
    pass


@pytest.fixture
def world(before):
    cfg, cur = before
    command.upgrade(cfg, "head")
    w = World()
    w.cfg, w.cur = cfg, cur
    w.author, w.reviewer = (
        _user(cur, "author@example.org"),
        _user(cur, "rev@example.org"),
    )
    journal = _journal(cur)
    w.manuscript = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscripts (id, owner_id, journal_id, editorial_state, file_path,"
        " original_filename, status) VALUES (%s, %s, %s, 'UNDER_REVIEW', '', '', 'UPLOADED')",
        (str(w.manuscript), str(w.author), str(journal)),
    )
    w.version = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscript_versions (id, manuscript_id, number, submitted_at)"
        " VALUES (%s, %s, 1, now())",
        (str(w.version), str(w.manuscript)),
    )
    return w


def _round(w, number=1, blind="DOUBLE_BLIND"):
    rid = uuid.uuid4()
    w.cur.execute(
        "INSERT INTO review_rounds (id, manuscript_id, version_id, number, blind_mode, started_at)"
        " VALUES (%s, %s, %s, %s, %s, %s)",
        (str(rid), str(w.manuscript), str(w.version), number, blind, NOW),
    )
    return rid


def _assignment(w, round_id, email="r@example.org", status="INVITED", user=None):
    aid = uuid.uuid4()
    w.cur.execute(
        "INSERT INTO review_assignments (id, round_id, invited_email, invited_name, status,"
        " user_id, invited_at) VALUES (%s, %s, %s, 'R', %s, %s, %s)",
        (str(aid), str(round_id), email, status, user and str(user), NOW),
    )
    return aid


def _review(w, assignment, recommendation=None, submitted=False):
    w.cur.execute(
        "INSERT INTO reviews (id, assignment_id, recommendation, submitted_at)"
        " VALUES (%s, %s, %s, %s)",
        (
            str(uuid.uuid4()),
            str(assignment),
            recommendation,
            NOW if submitted else None,
        ),
    )


def test_round_numbers_are_unique_per_manuscript(world):
    _round(world, 1)
    _round(world, 2, "SINGLE_BLIND")
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _round(world, 2)
    with pytest.raises(psycopg2.errors.CheckViolation):
        _round(world, 0)
    with pytest.raises(psycopg2.errors.CheckViolation):
        _round(world, 3, "OPEN")


def test_one_review_per_assignment(world):
    a = _assignment(world, _round(world), status="ACCEPTED", user=world.reviewer)
    _review(world, a)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _review(world, a)


def test_review_rules(world):
    r = _round(world)
    a1 = _assignment(world, r, "a@example.org", "ACCEPTED", world.reviewer)
    a2 = _assignment(world, r, "b@example.org", "ACCEPTED", world.reviewer)
    with pytest.raises(psycopg2.errors.CheckViolation):
        _review(world, a1, "MAYBE")
    with pytest.raises(psycopg2.errors.CheckViolation):
        _review(world, a1, None, submitted=True)  # submitted needs a recommendation
    _review(world, a2, "MINOR_REVISION", submitted=True)
    world.cur.execute("SELECT answers, assistant_used FROM reviews")
    assert world.cur.fetchone() == ({}, False)


def test_aliases_are_unique_both_ways(world):
    insert = "INSERT INTO reviewer_aliases (id, manuscript_id, user_id, number) VALUES (%s, %s, %s, %s)"
    other = _user(world.cur, "other@example.org")
    world.cur.execute(
        insert, (str(uuid.uuid4()), str(world.manuscript), str(world.reviewer), 1)
    )
    with pytest.raises(psycopg2.errors.UniqueViolation):
        world.cur.execute(
            insert, (str(uuid.uuid4()), str(world.manuscript), str(world.reviewer), 2)
        )
    with pytest.raises(psycopg2.errors.UniqueViolation):
        world.cur.execute(
            insert, (str(uuid.uuid4()), str(world.manuscript), str(other), 1)
        )


def test_assignment_rules(world):
    r = _round(world)
    _assignment(world, r, "Same@Example.org")
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _assignment(world, r, "same@example.org")  # still in play, any case
    with pytest.raises(psycopg2.errors.CheckViolation):
        _assignment(world, r, "x@example.org", "MAYBE")
    with pytest.raises(psycopg2.errors.CheckViolation):
        _assignment(world, r, "y@example.org", "ACCEPTED")  # accepted needs a user
    # A declined invitation doesn't block a new one to the same address
    declined = _assignment(world, r, "d@example.org", "DECLINED")
    _assignment(world, r, "d@example.org")
    world.cur.execute(
        "SELECT reminders_sent, status FROM review_assignments WHERE id = %s",
        (str(declined),),
    )
    assert world.cur.fetchone() == (0, "DECLINED")


def test_deleting_a_manuscript_removes_its_review_rows(world):
    a = _assignment(world, _round(world), status="ACCEPTED", user=world.reviewer)
    _review(world, a, "REJECT", submitted=True)
    world.cur.execute("DELETE FROM manuscripts WHERE id = %s", (str(world.manuscript),))
    for table in ("review_rounds", "review_assignments", "reviews"):
        world.cur.execute(f"SELECT count(*) FROM {table}")
        assert world.cur.fetchone() == (0,), table


def test_downgrade_and_upgrade_again(world):
    command.downgrade(world.cfg, BEFORE)
    for table in ("review_rounds", "review_assignments", "reviewer_aliases", "reviews"):
        assert not _exists(world.cur, "table", table)
    command.upgrade(world.cfg, "head")
    assert json.dumps(_round(world, 1), default=str)
