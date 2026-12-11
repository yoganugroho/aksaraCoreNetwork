"""
The submissions schema (SPEC-submissions, task S1) on a database built by
Alembic, seeded before the upgrade so the state backfill is tested. Shares
acnetwork_migtest with the other migration tests.
"""

import json
import uuid

import psycopg2
import pytest

from alembic import command
from alembic.config import Config
from app.core.config import settings

from .conftest import _PG_HOST, _PG_PASS, _PG_PORT, _PG_USER
from .test_membership_migration import DB_NAME, _connect, _journal, _user
from .test_migrations import API_ROOT
from .test_notifications_migration import _exists

BEFORE = "c7e2a9d4f318"  # head before the submissions migration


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


@pytest.fixture
def upgraded(before):
    cfg, cur = before
    command.upgrade(cfg, "head")
    return cfg, cur, _user(cur, "owner@example.org"), _journal(cur)


def _manuscript(cur, owner, journal=None, state=None, number=None):
    mid = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscripts (id, owner_id, journal_id, editorial_state, number,"
        " file_path, original_filename, status)"
        " VALUES (%s, %s, %s, %s, %s, 'k', 'p.pdf', 'UPLOADED')",
        (str(mid), str(owner), journal and str(journal), state, number),
    )
    return mid


def _contributor(cur, manuscript, position, corresponding=False):
    cid = uuid.uuid4()
    cur.execute(
        "INSERT INTO contributors (id, manuscript_id, position, display_name, is_corresponding)"
        " VALUES (%s, %s, %s, 'A', %s)",
        (str(cid), str(manuscript), position, corresponding),
    )
    return cid


# ── Backfill of the state ─────────────────────────────────────────────────


def test_existing_journal_manuscripts_become_submitted(before, capsys):
    cfg, cur = before
    owner, journal = _user(cur, "owner@example.org"), _journal(cur)
    personal = _manuscript_before(cur, owner)
    in_journal = _manuscript_before(cur, owner, journal)

    command.upgrade(cfg, "head")

    cur.execute("SELECT id, editorial_state FROM manuscripts")
    states = {str(r[0]): r[1] for r in cur.fetchall()}
    assert states == {str(personal): None, str(in_journal): "SUBMITTED"}
    assert "1 journal manuscripts set to SUBMITTED" in capsys.readouterr().out


def _manuscript_before(cur, owner, journal=None):
    """A Phase 0 row, inserted before the new columns exist."""
    mid = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscripts (id, owner_id, journal_id, file_path, original_filename, status)"
        " VALUES (%s, %s, %s, 'k', 'p.pdf', 'UPLOADED')",
        (str(mid), str(owner), journal and str(journal)),
    )
    return mid


# ── Constraints ───────────────────────────────────────────────────────────


def test_state_iff_journal(upgraded):
    _, cur, owner, journal = upgraded
    _manuscript(cur, owner)
    _manuscript(cur, owner, journal, "DRAFT")
    with pytest.raises(psycopg2.errors.CheckViolation):
        _manuscript(cur, owner, journal)
    with pytest.raises(psycopg2.errors.CheckViolation):
        _manuscript(cur, owner, None, "DRAFT")


def test_unknown_state_refused(upgraded):
    _, cur, owner, journal = upgraded
    with pytest.raises(psycopg2.errors.CheckViolation):
        # PUBLISHED became a state in M2 (production T1)
        _manuscript(cur, owner, journal, "NOT_A_STATE")


def test_number_unique_per_journal_and_positive(upgraded):
    _, cur, owner, journal = upgraded
    other = _journal(cur)
    _manuscript(cur, owner, journal, "SUBMITTED", 1)
    _manuscript(cur, owner, other, "SUBMITTED", 1)
    _manuscript(cur, owner, journal, "DRAFT")  # drafts have no number
    _manuscript(cur, owner, journal, "DRAFT")
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _manuscript(cur, owner, journal, "SUBMITTED", 1)
    with pytest.raises(psycopg2.errors.CheckViolation):
        _manuscript(cur, owner, journal, "SUBMITTED", 0)


def test_one_texts_row_per_language(upgraded):
    _, cur, owner, journal = upgraded
    m = _manuscript(cur, owner, journal, "DRAFT")
    insert = (
        "INSERT INTO manuscript_texts (id, manuscript_id, language, keywords)"
        " VALUES (%s, %s, %s, %s)"
    )
    cur.execute(insert, (str(uuid.uuid4()), str(m), "en", json.dumps(["a"])))
    cur.execute(insert, (str(uuid.uuid4()), str(m), "id", None))
    with pytest.raises(psycopg2.errors.UniqueViolation):
        cur.execute(insert, (str(uuid.uuid4()), str(m), "en", None))


def test_contributor_positions_and_one_corresponding(upgraded):
    _, cur, owner, journal = upgraded
    m, other = (
        _manuscript(cur, owner, journal, "DRAFT"),
        _manuscript(cur, owner, journal, "DRAFT"),
    )
    _contributor(cur, m, 1, corresponding=True)
    _contributor(cur, m, 2)
    _contributor(cur, other, 1, corresponding=True)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _contributor(cur, m, 2)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _contributor(cur, m, 3, corresponding=True)
    with pytest.raises(psycopg2.errors.CheckViolation):
        _contributor(cur, m, 0)
    cid = _contributor(cur, m, 4)
    with pytest.raises(psycopg2.errors.CheckViolation):
        cur.execute(
            "UPDATE contributors SET confirmation = 'MAYBE' WHERE id = %s", (str(cid),)
        )


def test_contributor_defaults_and_cascade(upgraded):
    _, cur, owner, journal = upgraded
    m = _manuscript(cur, owner, journal, "DRAFT")
    cid = _contributor(cur, m, 1)
    cur.execute(
        "INSERT INTO contributor_affiliations (id, contributor_id, position, name, ror_id)"
        " VALUES (%s, %s, 1, 'Caltech', '05dxps055')",
        (str(uuid.uuid4()), str(cid)),
    )
    cur.execute(
        "SELECT orcid_verified, credit_roles, is_corresponding, confirmation"
        " FROM contributors WHERE id = %s",
        (str(cid),),
    )
    assert cur.fetchone() == (False, [], False, None)

    cur.execute("DELETE FROM manuscripts WHERE id = %s", (str(m),))
    for table in ("contributors", "contributor_affiliations"):
        cur.execute(f"SELECT count(*) FROM {table}")
        assert cur.fetchone() == (0,)


def test_reviewer_suggestion_kind(upgraded):
    _, cur, owner, journal = upgraded
    m = _manuscript(cur, owner, journal, "DRAFT")
    insert = "INSERT INTO reviewer_suggestions (id, manuscript_id, kind, name) VALUES (%s, %s, %s, 'R')"
    cur.execute(insert, (str(uuid.uuid4()), str(m), "SUGGESTED"))
    cur.execute(insert, (str(uuid.uuid4()), str(m), "EXCLUDED"))
    with pytest.raises(psycopg2.errors.CheckViolation):
        cur.execute(insert, (str(uuid.uuid4()), str(m), "MAYBE"))


def test_response_to_reviewers_component(upgraded):
    _, cur, owner, journal = upgraded
    m = _manuscript(cur, owner, journal, "DRAFT")
    vid = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscript_versions (id, manuscript_id, number, snapshot)"
        " VALUES (%s, %s, 2, '{}')",
        (str(vid), str(m)),
    )
    cur.execute(
        "INSERT INTO files (id, manuscript_id, version_id, stage, component, storage_key,"
        " original_filename) VALUES (%s, %s, %s, 'SUBMISSION', 'RESPONSE_TO_REVIEWERS', 'k', 'r.pdf')",
        (str(uuid.uuid4()), str(m), str(vid)),
    )


# ── Downgrade ─────────────────────────────────────────────────────────────


def test_downgrade_and_upgrade_again(before):
    cfg, cur = before
    owner, journal = _user(cur, "owner@example.org"), _journal(cur)
    kept = _manuscript_before(cur, owner, journal)
    command.upgrade(cfg, "head")

    command.downgrade(cfg, BEFORE)
    for table in (
        "manuscript_texts",
        "contributors",
        "contributor_affiliations",
        "reviewer_suggestions",
        "submission_counters",
    ):
        assert not _exists(cur, "table", table)
    cur.execute(
        "SELECT 1 FROM information_schema.columns"
        " WHERE table_name = 'manuscripts' AND column_name = 'editorial_state'"
    )
    assert cur.fetchone() is None

    command.upgrade(cfg, "head")
    cur.execute("SELECT editorial_state FROM manuscripts WHERE id = %s", (str(kept),))
    assert cur.fetchone() == ("SUBMITTED",)
