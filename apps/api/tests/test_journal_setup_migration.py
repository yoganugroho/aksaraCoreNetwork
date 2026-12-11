"""
Journal settings columns and the short-name backfill (SPEC-journal-setup R1–R5,
R7; task J1), on a database built by Alembic and seeded with journals before
the upgrade. Shares acnetwork_migtest with the other migration tests.
"""

import re
import uuid

import psycopg2
import pytest

from alembic import command
from alembic.config import Config
from app.core.config import settings
from app.models import Journal

from .conftest import _PG_HOST, _PG_PASS, _PG_PORT, _PG_USER
from .test_membership_migration import DB_NAME, _connect
from .test_migrations import API_ROOT

BEFORE = "b3e6f0a17c52"  # head before the journal settings migration
SHORT_NAME = re.compile(r"^[a-z0-9-]{2,20}$")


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


def _seed(cur, name):
    jid = uuid.uuid4()
    cur.execute("INSERT INTO journals (id, name) VALUES (%s, %s)", (str(jid), name))
    return jid


def _short_names(cur):
    cur.execute("SELECT id, short_name FROM journals")
    return {str(jid): short for jid, short in cur.fetchall()}


@pytest.fixture
def upgraded(before):
    cfg, cur = before
    command.upgrade(cfg, "head")
    return cfg, cur


# ── Backfill (criterion 8) ────────────────────────────────────────────────


def test_backfill_makes_unique_short_names_from_names(before):
    cfg, cur = before
    seeded = {
        "eco1": _seed(cur, "Journal of Ecology"),
        "eco2": _seed(cur, "Journal of Ecology"),
        "eco3": _seed(cur, "journal of ecology!"),
        "accents": _seed(cur, "Études Écologiques"),
        "japanese": _seed(cur, "日本生態学会誌"),
        "short": _seed(cur, "X"),
        "long": _seed(cur, "International Review of Tropical Agricultural Science"),
    }

    command.upgrade(cfg, "head")

    names = _short_names(cur)
    got = {key: names[str(jid)] for key, jid in seeded.items()}
    assert got["eco1"] == "journal-of-ecology"
    assert {got["eco2"], got["eco3"]} == {"journal-of-ecology-2", "journal-of-ecology-3"}
    assert got["accents"] == "etudes-ecologiques"
    assert {got["japanese"], got["short"]} == {"journal-1", "journal-2"}
    assert got["long"] == "international-review"
    assert len(set(names.values())) == len(names)
    assert all(SHORT_NAME.match(s) for s in names.values())


def test_backfill_gives_existing_journals_the_defaults(before):
    cfg, cur = before
    jid = _seed(cur, "Old Journal")
    command.upgrade(cfg, "head")

    cur.execute(
        "SELECT description, publisher, issn_print, issn_online, contact_email,"
        " author_guidelines, primary_language, other_languages, default_license,"
        " blind_mode, reviewers_per_paper, review_days, allow_suggested_reviewers,"
        " require_coauthor_confirmation, open_for_submissions, ai_enabled,"
        " allowed_assistants, allowed_providers, ai_local_only,"
        " author_disclosure_required, author_consent_required"
        " FROM journals WHERE id = %s",
        (str(jid),),
    )
    assert cur.fetchone() == (
        None, None, None, None, None, None, None, [], None,
        "DOUBLE_BLIND", 2, 21, False, False, False, False,
        [], [], False, True, False,
    )  # fmt: skip


def test_a_journal_inserted_without_a_short_name_gets_a_placeholder(upgraded):
    _, cur = upgraded
    first, second = _seed(cur, "New"), _seed(cur, "New")
    names = _short_names(cur)
    assert names[str(first)] != names[str(second)]
    for jid in (first, second):
        assert re.fullmatch(r"journal-[0-9a-f]{8}", names[str(jid)])


# ── Constraints ───────────────────────────────────────────────────────────


def _set(cur, jid, column, value):
    cur.execute(f"UPDATE journals SET {column} = %s WHERE id = %s", (value, str(jid)))


def test_short_name_is_unique_and_well_formed(upgraded):
    _, cur = upgraded
    a, b = _seed(cur, "A"), _seed(cur, "B")
    _set(cur, a, "short_name", "ab")
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _set(cur, b, "short_name", "ab")
    for bad in ("a", "Upper", "under_score", "spa ce", "-"):
        with pytest.raises(psycopg2.errors.CheckViolation):
            _set(cur, b, "short_name", bad)
    with pytest.raises(psycopg2.errors.StringDataRightTruncation):
        _set(cur, b, "short_name", "x" * 21)
    with pytest.raises(psycopg2.errors.NotNullViolation):
        _set(cur, b, "short_name", None)


def test_blind_mode_and_ranges(upgraded):
    _, cur = upgraded
    jid = _seed(cur, "J")
    for ok in ("SINGLE_BLIND", "DOUBLE_BLIND"):
        _set(cur, jid, "blind_mode", ok)
    for column, ok, bad in (
        ("reviewers_per_paper", (1, 5), (0, 6)),
        ("review_days", (7, 90), (6, 91)),
    ):
        for value in ok:
            _set(cur, jid, column, value)
        for value in bad:
            with pytest.raises(psycopg2.errors.CheckViolation):
                _set(cur, jid, column, value)
    with pytest.raises(psycopg2.errors.CheckViolation):
        _set(cur, jid, "blind_mode", "TRIPLE_BLIND")


# ── Downgrade ─────────────────────────────────────────────────────────────


def test_downgrade_and_upgrade_again(before):
    cfg, cur = before
    jid = _seed(cur, "Kept Journal")
    command.upgrade(cfg, "head")

    command.downgrade(cfg, BEFORE)
    cur.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'journals'"
    )
    assert {r[0] for r in cur.fetchall()} == {
        "id", "name", "scope", "review_guidelines", "created_at", "updated_at"
    }  # fmt: skip

    command.upgrade(cfg, "head")
    assert _short_names(cur)[str(jid)] == "kept-journal"


def test_model_declares_the_same_constraints():
    """create_all-built test databases must match migrated ones."""
    names = {c.name for c in Journal.__table__.constraints}
    assert {
        "uq_journals_short_name",
        "ck_journals_short_name_format",
        "ck_journals_blind_mode",
        "ck_journals_reviewers_per_paper_range",
        "ck_journals_review_days_range",
    } <= names
    assert not Journal.__table__.c.short_name.nullable
    assert Journal.__table__.c.short_name.server_default is not None
