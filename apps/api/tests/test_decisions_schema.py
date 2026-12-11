"""
The decisions schema and catalog (SPEC-decisions, task D1), on a database
built by Alembic. Shares acnetwork_migtest with the other migration tests.
The catalog tests need no database.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import psycopg2
import pytest
from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

from alembic import command
from alembic.config import Config
from app.core.config import settings
from app.decisions.catalog import PLACEHOLDERS, TYPES, template_text
from app.editorial_workflow.transitions import TABLE, Role
from app.models.manuscript import EditorialState
from app.peer_review.catalog import RECOMMENDATIONS

from .conftest import _PG_HOST, _PG_PASS, _PG_PORT, _PG_USER
from .test_membership_migration import DB_NAME, _connect, _journal, _user
from .test_migrations import API_ROOT
from .test_notifications_migration import _exists

BEFORE = "e3f9b1c7d204"  # head before the decisions migration
NOW = datetime.now(UTC)


# ── Catalog (no database) ─────────────────────────────────────────────────


def test_the_four_types_with_target_states_and_roles():
    """Decision 1: only the EIC accepts or rejects."""
    eic, both = {Role.EIC}, {Role.HANDLING_EDITOR, Role.EIC}
    assert {t.id: (t.target, set(t.roles)) for t in TYPES.values()} == {
        "ACCEPT": (EditorialState.ACCEPTED, eic),
        "MINOR_REVISION": (EditorialState.REVISION_REQUESTED, both),
        "MAJOR_REVISION": (EditorialState.REVISION_REQUESTED, both),
        "REJECT": (EditorialState.REJECTED, eic),
    }


def test_the_types_agree_with_the_workflow_table():
    rows = {
        r.to_state: r.roles
        for r in TABLE
        if r.requested_by == "decisions"
        and r.from_state == EditorialState.AWAITING_DECISION
    }
    for t in TYPES.values():
        assert t.target in rows, t.id
        assert t.roles <= rows[t.target], t.id


def test_the_types_are_the_review_recommendations():
    assert list(TYPES) == [r.id for r in RECOMMENDATIONS]


def test_due_date_defaults_are_decision_6():
    assert {t.id: t.revision_due for t in TYPES.values()} == {
        "ACCEPT": None,
        "MINOR_REVISION": timedelta(days=14),
        "MAJOR_REVISION": timedelta(days=60),
        "REJECT": None,
    }


def test_one_template_per_type_using_only_the_placeholders():
    env = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
    context = {p: f"<{p}>" for p in PLACEHOLDERS}
    for t in TYPES.values():
        text = env.from_string(template_text(t.id)).render(**context)
        assert "<author_name>" in text and "<reviews_block>" in text, t.id
        revision = t.revision_due is not None
        assert ("<due_date>" in text) == revision, t.id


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
    w.author, w.editor = (
        _user(cur, "author@example.org"),
        _user(cur, "editor@example.org"),
    )
    journal = _journal(cur)
    w.manuscript = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscripts (id, owner_id, journal_id, editorial_state, file_path,"
        " original_filename, status)"
        " VALUES (%s, %s, %s, 'AWAITING_DECISION', '', '', 'UPLOADED')",
        (str(w.manuscript), str(w.author), str(journal)),
    )
    w.version = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscript_versions (id, manuscript_id, number, submitted_at)"
        " VALUES (%s, %s, 1, now())",
        (str(w.version), str(w.manuscript)),
    )
    return w


def _decision(
    w,
    kind="DECISION",
    type_="MAJOR_REVISION",
    status="DRAFT",
    sent=False,
    due=None,
):
    did = uuid.uuid4()
    w.cur.execute(
        "INSERT INTO decisions (id, manuscript_id, version_id, kind, type, status,"
        " revision_due_on, created_by, sent_by, sent_at)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            str(did),
            str(w.manuscript),
            str(w.version),
            kind,
            type_,
            status,
            due,
            str(w.editor),
            str(w.editor) if sent else None,
            NOW if sent else None,
        ),
    )
    return did


def _send(w, did):
    w.cur.execute(
        "UPDATE decisions SET status = 'SENT', sent_at = now(), sent_by = %s"
        " WHERE id = %s",
        (str(w.editor), str(did)),
    )


def test_defaults(world):
    did = _decision(world)
    world.cur.execute(
        "SELECT included_review_ids, attachment_ids, letter_text, round_id"
        " FROM decisions WHERE id = %s",
        (str(did),),
    )
    assert world.cur.fetchone() == ([], [], None, None)


def test_one_draft_per_manuscript(world):
    """Criterion 6."""
    first = _decision(world)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _decision(world, type_="REJECT")
    # Recommendations and sent decisions don't count
    _decision(world, kind="RECOMMENDATION", type_="ACCEPT")
    _decision(world, kind="RECOMMENDATION", type_="REJECT")
    _send(world, first)
    _decision(world, type_="ACCEPT")


def test_a_draft_can_change_and_be_sent(world):
    did = _decision(world)
    world.cur.execute(
        "UPDATE decisions SET letter_text = 'Dear', revision_due_on = %s WHERE id = %s",
        (date(2027, 1, 1), str(did)),
    )
    _send(world, did)
    world.cur.execute("SELECT status FROM decisions WHERE id = %s", (str(did),))
    assert world.cur.fetchone() == ("SENT",)


def test_a_sent_row_is_never_updated(world):
    """Decision 3: a sent decision is final."""
    did = _decision(world, status="SENT", sent=True)
    for change in (
        "letter_text = 'changed'",
        "status = 'DRAFT', sent_at = NULL, sent_by = NULL",
        "included_review_ids = '[\"x\"]'",
    ):
        with pytest.raises(psycopg2.errors.RaiseException, match="sent"):
            world.cur.execute(
                f"UPDATE decisions SET {change} WHERE id = %s", (str(did),)
            )


def test_value_rules(world):
    for kwargs in (
        {"kind": "VOTE"},
        {"type_": "TRANSFER"},
        {"status": "WITHDRAWN"},
        {"status": "SENT"},  # sent needs sent_at and sent_by
        {"type_": "ACCEPT", "due": date(2027, 1, 1)},  # due date only for revisions
    ):
        with pytest.raises(psycopg2.errors.CheckViolation):
            _decision(world, **kwargs)


def test_deleting_a_manuscript_removes_its_decisions(world):
    _decision(world, status="SENT", sent=True)
    _decision(world)
    world.cur.execute("DELETE FROM manuscripts WHERE id = %s", (str(world.manuscript),))
    world.cur.execute("SELECT count(*) FROM decisions")
    assert world.cur.fetchone() == (0,)


def test_downgrade_and_upgrade_again(world):
    command.downgrade(world.cfg, BEFORE)
    assert not _exists(world.cur, "table", "decisions")
    world.cur.execute("SELECT 1 FROM pg_proc WHERE proname = 'decisions_sent_is_final'")
    assert world.cur.fetchone() is None
    command.upgrade(world.cfg, "head")
    did = _decision(world, status="SENT", sent=True)
    with pytest.raises(psycopg2.errors.RaiseException):
        world.cur.execute(
            "UPDATE decisions SET letter_text = 'x' WHERE id = %s", (str(did),)
        )
