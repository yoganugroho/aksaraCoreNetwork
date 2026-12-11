"""
The production schema and catalog (tasks/production T2), on a database built
by Alembic. Shares acnetwork_migtest with the other migration tests. The
catalog tests need no database.
"""

import uuid
from datetime import timedelta

import psycopg2
import pytest

from alembic import command
from app.editorial_workflow.transitions import ROWS, Role
from app.models.manuscript import EditorialState as State
from app.production.catalog import (
    ANSWERS_FOR_THE_AUTHOR,
    REMIND_AUTHOR_AFTER,
    RUNS_PRODUCTION,
    SIGN_OFF_WITHOUT_AUTHOR_AFTER,
)

from .test_membership_migration import _journal, _user
from .test_notifications_migration import _exists
from .test_submissions_migration import before  # noqa: F401

BEFORE_T2 = "c5b8e2f4a913"  # production states and stages (T1)


# ── Catalog (no database) ─────────────────────────────────────────────────


def test_timeouts_are_spec_r4_and_r5():
    assert timedelta(days=14) == SIGN_OFF_WITHOUT_AUTHOR_AFTER  # decision 2
    assert timedelta(days=7) == REMIND_AUTHOR_AFTER


def test_roles_agree_with_the_workflow_table():
    """Production R1 (no new journal role, decision 1) and R2."""
    assert {Role.HANDLING_EDITOR, Role.EIC} == RUNS_PRODUCTION
    for to in (State.IN_COPYEDIT, State.IN_PRODUCTION):
        assert ROWS[(State.ACCEPTED, to)].roles == RUNS_PRODUCTION
    assert {Role.SUBMITTER, Role.CORRESPONDING_AUTHOR} == ANSWERS_FOR_THE_AUTHOR
    assert (
        ROWS[(State.IN_COPYEDIT, State.IN_PRODUCTION)].roles == ANSWERS_FOR_THE_AUTHOR
    )


# ── Schema ────────────────────────────────────────────────────────────────


class World:
    pass


@pytest.fixture
def world(before):  # noqa: F811
    cfg, cur = before
    command.upgrade(cfg, "head")
    w = World()
    w.cfg, w.cur = cfg, cur
    w.author = _user(cur, "author@example.org")
    w.editor = _user(cur, "editor@example.org")
    journal = _journal(cur)
    w.m = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscripts (id, owner_id, journal_id, editorial_state, file_path,"
        " original_filename, status)"
        " VALUES (%s, %s, %s, 'IN_COPYEDIT', '', '', 'UPLOADED')",
        (str(w.m), str(w.author), str(journal)),
    )
    w.v = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscript_versions (id, manuscript_id, number, submitted_at)"
        " VALUES (%s, %s, 1, now())",
        (str(w.v), str(w.m)),
    )
    return w


def _file(w, stage):
    fid = uuid.uuid4()
    w.cur.execute(
        "INSERT INTO files (id, manuscript_id, version_id, stage, storage_key,"
        " original_filename) VALUES (%s, %s, %s, %s, 'k', 'f.pdf')",
        (str(fid), str(w.m), str(w.v), stage),
    )
    return fid


def _round(w, number=1, status="OPEN", answered=False, note=None, author_file=None):
    rid = uuid.uuid4()
    w.cur.execute(
        "INSERT INTO copyedit_rounds (id, manuscript_id, version_id, number, status,"
        " editor_file_id, editor_note, sent_by, answered_by, answered_at,"
        " answer_note, author_file_id)"
        " VALUES (%s, %s, %s, %s, %s, %s, 'Please check', %s, %s,"
        f" {'now()' if answered else 'NULL'}, %s, %s)",
        (
            str(rid),
            str(w.m),
            str(w.v),
            number,
            status,
            str(_file(w, "COPYEDIT")),
            str(w.editor),
            str(w.author) if answered else None,
            note,
            author_file and str(author_file),
        ),
    )
    return rid


def _proof(w, status="REQUESTED", answered=False, note=None, signed=False, **kw):
    pid = uuid.uuid4()
    w.cur.execute(
        "INSERT INTO proofs (id, manuscript_id, galley_file_id, status, requested_by,"
        " author_answered_by, author_answered_at, author_note, author_file_id,"
        " signed_off_by, signed_off_at, override_reason)"
        f" VALUES (%s, %s, %s, %s, %s, %s, {'now()' if answered else 'NULL'}, %s, %s,"
        f" %s, {'now()' if signed else 'NULL'}, %s)",
        (
            str(pid),
            str(w.m),
            str(_file(w, "GALLEY")),
            status,
            str(w.editor),
            str(w.author) if answered else None,
            note,
            kw.get("author_file") and str(kw["author_file"]),
            str(w.editor) if signed else None,
            kw.get("override"),
        ),
    )
    return pid


def test_defaults_and_timestamps(world):
    rid = _round(world)
    world.cur.execute(
        "SELECT status, sent_at IS NOT NULL FROM copyedit_rounds WHERE id = %s",
        (str(rid),),
    )
    assert world.cur.fetchone() == ("OPEN", True)
    pid = _proof(world)
    world.cur.execute(
        "SELECT status, requested_at IS NOT NULL FROM proofs WHERE id = %s",
        (str(pid),),
    )
    assert world.cur.fetchone() == ("REQUESTED", True)


def test_one_open_round_per_manuscript_and_numbers_unique(world):
    first = _round(world)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _round(world, number=2)
    world.cur.execute(
        "UPDATE copyedit_rounds SET status = 'CHANGES_REQUESTED', answered_at = now(),"
        " answer_note = 'Fix table 2' WHERE id = %s",
        (str(first),),
    )
    _round(world, number=2)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _round(world, number=2, status="APPROVED", answered=True)


def test_round_value_rules(world):
    for kwargs in (
        {"status": "LOST"},
        {"number": 0},
        {"status": "APPROVED"},  # answered needs answered_at
        {"answered": True},  # an open round has no answer
        {"status": "CHANGES_REQUESTED", "answered": True},  # needs a note
        {"status": "CHANGES_REQUESTED", "answered": True, "note": "  "},
        # only a request for changes carries the author's own file
        {"status": "APPROVED", "answered": True, "author_file": "COPYEDIT"},
    ):
        if kwargs.get("author_file"):
            kwargs["author_file"] = _file(world, kwargs["author_file"])
        with pytest.raises(psycopg2.errors.CheckViolation):
            _round(world, **{"number": 9, **kwargs})
    _round(world, status="CHANGES_REQUESTED", answered=True, note="Fix it")


def test_an_answered_round_is_never_changed(world):
    rid = _round(world, status="APPROVED", answered=True)
    for change in ("status = 'OPEN', answered_at = NULL", "editor_note = 'x'"):
        with pytest.raises(psycopg2.errors.RaiseException, match="answered"):
            world.cur.execute(
                f"UPDATE copyedit_rounds SET {change} WHERE id = %s", (str(rid),)
            )


def test_one_unfinished_proof_per_manuscript(world):
    first = _proof(world)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _proof(world)
    world.cur.execute(
        "UPDATE proofs SET status = 'AUTHOR_APPROVED', author_answered_at = now()"
        " WHERE id = %s",
        (str(first),),
    )
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _proof(world)  # an approved proof still waits for the editor
    world.cur.execute(
        "UPDATE proofs SET status = 'SIGNED_OFF', signed_off_at = now() WHERE id = %s",
        (str(first),),
    )
    _proof(world)


def test_proof_value_rules(world):
    for kwargs in (
        {"status": "LOST"},
        {"answered": True},  # a requested proof has no answer
        {"status": "AUTHOR_APPROVED"},  # needs the answer time
        {"status": "CORRECTIONS_SENT", "answered": True},  # needs a note
        {"status": "SIGNED_OFF"},  # needs signed_off_at
        {"signed": True},  # signed_off_at only when SIGNED_OFF
        # signed off without the author's answer needs a reason (decision 2)
        {"status": "SIGNED_OFF", "signed": True},
        {"status": "SIGNED_OFF", "signed": True, "override": " "},
        # a reason only when the author didn't answer
        {"status": "SIGNED_OFF", "signed": True, "answered": True, "override": "x"},
        {"status": "AUTHOR_APPROVED", "answered": True, "author_file": True},
    ):
        if kwargs.get("author_file"):
            kwargs["author_file"] = _file(world, "GALLEY")
        with pytest.raises(psycopg2.errors.CheckViolation):
            _proof(world, **kwargs)
    _proof(world, status="SIGNED_OFF", signed=True, override="No answer in 14 days")
    _proof(world, status="SIGNED_OFF", signed=True, answered=True)
    _proof(world, status="CORRECTIONS_SENT", answered=True, note="Page 3")


def test_a_finished_proof_is_never_changed(world):
    for status, kw in (
        ("CORRECTIONS_SENT", {"answered": True, "note": "Page 3"}),
        ("SIGNED_OFF", {"answered": True, "signed": True}),
    ):
        pid = _proof(world, status=status, **kw)
        with pytest.raises(psycopg2.errors.RaiseException, match="finished"):
            world.cur.execute(
                "UPDATE proofs SET author_note = 'changed' WHERE id = %s", (str(pid),)
            )


def test_deleting_a_user_or_manuscript_still_works(world):
    """The triggers guard content only: ON DELETE SET NULL on a user and the
    manuscript's cascade go through."""
    _round(world, status="APPROVED", answered=True)
    _proof(world, status="SIGNED_OFF", answered=True, signed=True)
    world.cur.execute("DELETE FROM users WHERE id = %s", (str(world.editor),))
    world.cur.execute("SELECT sent_by FROM copyedit_rounds")
    assert world.cur.fetchone() == (None,)
    world.cur.execute("DELETE FROM manuscripts WHERE id = %s", (str(world.m),))
    for table in ("copyedit_rounds", "proofs"):
        world.cur.execute(f"SELECT count(*) FROM {table}")
        assert world.cur.fetchone() == (0,), table


def test_one_skip_note_per_manuscript(world):
    insert = "INSERT INTO copyedit_skips (id, manuscript_id, note) VALUES (%s, %s, %s)"
    with pytest.raises(psycopg2.errors.CheckViolation):
        world.cur.execute(insert, (str(uuid.uuid4()), str(world.m), " "))
    world.cur.execute(
        insert, (str(uuid.uuid4()), str(world.m), "Formatted by the author")
    )
    with pytest.raises(psycopg2.errors.UniqueViolation):
        world.cur.execute(insert, (str(uuid.uuid4()), str(world.m), "Again"))


def test_downgrade_and_upgrade_again(world):
    command.downgrade(world.cfg, BEFORE_T2)
    for table in ("copyedit_rounds", "copyedit_skips", "proofs"):
        assert not _exists(world.cur, "table", table)
    world.cur.execute(
        "SELECT 1 FROM pg_proc WHERE proname IN"
        " ('copyedit_rounds_answered_is_final', 'proofs_finished_is_final')"
    )
    assert world.cur.fetchone() is None
    command.upgrade(world.cfg, "head")
    rid = _round(world, status="APPROVED", answered=True)
    with pytest.raises(psycopg2.errors.RaiseException):
        world.cur.execute(
            "UPDATE copyedit_rounds SET editor_note = 'x' WHERE id = %s", (str(rid),)
        )
