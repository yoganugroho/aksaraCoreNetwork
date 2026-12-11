"""
The ai_runs ledger and its related columns (SPEC-ai-gateway R3, R4; task G1),
on a database built by Alembic and seeded before the upgrade, so the
manuscript_sections backfill is tested. Shares acnetwork_migtest with the
other migration tests.
"""

import uuid

import psycopg2
import pytest

from alembic import command
from alembic.config import Config
from app.core.config import settings
from app.models import AIProviderConfig, AIRun, ManuscriptSection, ReviewComment

from .conftest import _PG_HOST, _PG_PASS, _PG_PORT, _PG_USER
from .test_files_migration import _file, _manuscript, _version
from .test_membership_migration import DB_NAME, _connect, _journal, _user
from .test_migrations import API_ROOT
from .test_notifications_migration import _exists

BEFORE = "c9d4e2f81a37"  # head before the ai_runs migration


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


@pytest.fixture
def upgraded(before):
    cfg, cur = before
    command.upgrade(cfg, "head")
    return cfg, cur


def _uploaded(cur, owner):
    """A manuscript with version 1 and its SUBMISSION file, as an upload makes it."""
    m = _manuscript(cur, owner)
    _file(cur, m, _version(cur, m, 1), "SUBMISSION", "MANUSCRIPT")
    return m


def _section(cur, manuscript):
    sid = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscript_sections (id, manuscript_id, type, text)"
        " VALUES (%s, %s, 'introduction', 'Text')",
        (str(sid), str(manuscript)),
    )
    return sid


def _config(cur, owner=None, journal=None, is_default=False):
    cid = uuid.uuid4()
    cur.execute(
        "INSERT INTO ai_provider_configs (id, owner_id, journal_id, provider,"
        " encrypted_api_key, is_active, is_default)"
        " VALUES (%s, %s, %s, 'openai', 'enc', true, %s)",
        (str(cid), owner and str(owner), journal and str(journal), is_default),
    )
    return cid


def _run(cur, **values):
    rid = uuid.uuid4()
    row = {
        "assistant": "PERSONAL_REVIEW",
        "audience": "OWNER",
        "requester_type": "USER",
        "status": "SUCCEEDED",
        **values,
    }
    cols = ", ".join(["id", *row])
    marks = ", ".join(["%s"] * (len(row) + 1))
    cur.execute(
        f"INSERT INTO ai_runs ({cols}) VALUES ({marks})", (str(rid), *row.values())
    )
    return rid


# ── Backfill ──────────────────────────────────────────────────────────────


def test_sections_point_at_their_version_1_file(before, capsys):
    cfg, cur = before
    owner = _user(cur, "owner@example.org")
    m1, m2 = _uploaded(cur, owner), _uploaded(cur, owner)
    sections = {_section(cur, m1): m1, _section(cur, m1): m1, _section(cur, m2): m2}

    command.upgrade(cfg, "head")

    cur.execute(
        "SELECT s.id, s.manuscript_id, f.manuscript_id, f.stage, v.number"
        " FROM manuscript_sections s JOIN files f ON f.id = s.file_id"
        " JOIN manuscript_versions v ON v.id = f.version_id"
    )
    rows = cur.fetchall()
    assert len(rows) == len(sections)
    for sid, s_mid, f_mid, stage, number in rows:
        assert str(s_mid) == str(sections[uuid.UUID(str(sid))]) == str(f_mid)
        assert (stage, number) == ("SUBMISSION", 1)
    assert (
        "ai_runs: 3 of 3 manuscript sections linked to their file"
        in capsys.readouterr().out
    )


def test_existing_configs_stay_personal(before):
    cfg, cur = before
    owner = _user(cur, "owner@example.org")
    cid = uuid.uuid4()
    cur.execute(
        "INSERT INTO ai_provider_configs (id, owner_id, provider, encrypted_api_key, is_active)"
        " VALUES (%s, %s, 'openai', 'enc', true)",
        (str(cid), str(owner)),
    )
    command.upgrade(cfg, "head")
    cur.execute(
        "SELECT owner_id, journal_id, is_default FROM ai_provider_configs WHERE id = %s",
        (str(cid),),
    )
    assert cur.fetchone() == (str(owner), None, False)


# ── Constraints ───────────────────────────────────────────────────────────


def test_a_config_belongs_to_exactly_one_owner_or_journal(upgraded):
    _, cur = upgraded
    owner, journal = _user(cur, "o@example.org"), _journal(cur)
    _config(cur, owner=owner)
    _config(cur, journal=journal)
    with pytest.raises(psycopg2.errors.CheckViolation):
        _config(cur, owner=owner, journal=journal)
    with pytest.raises(psycopg2.errors.CheckViolation):
        _config(cur)


def test_a_journal_has_at_most_one_default_config(upgraded):
    _, cur = upgraded
    journal, other = _journal(cur), _journal(cur)
    _config(cur, journal=journal, is_default=True)
    _config(cur, journal=journal)
    _config(cur, journal=other, is_default=True)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _config(cur, journal=journal, is_default=True)


def test_ai_run_values(upgraded):
    _, cur = upgraded
    _run(
        cur,
        assistant="REVIEW_ASSISTANT",
        journal_id=str(uuid.uuid4()),
        manuscript_id=str(uuid.uuid4()),
        version_id=str(uuid.uuid4()),
        input_file_id=str(uuid.uuid4()),
        audience="REVIEWER",
        requester_type="USER",
        requester_id=str(uuid.uuid4()),
        job_id=str(uuid.uuid4()),
        provider="openai",
        model="gpt-4o",
        key_source="JOURNAL",
        prompt_template_id="review.system",
        prompt_template_version=1,
        input_hash="a" * 64,
        tokens_in=10,
        tokens_out=20,
        cost_usd="0.000123",
        latency_ms=850,
        output="text",
    )
    _run(cur, status="REFUSED", reason="ai-disabled")
    for column, bad in (
        ("audience", "EVERYONE"),
        ("requester_type", "ROBOT"),
        ("status", "MAYBE"),
        ("key_source", "SHARED"),
        ("disposition", "LOST"),
    ):
        with pytest.raises(psycopg2.errors.CheckViolation):
            _run(cur, **{column: bad})
    cur.execute("SELECT disposition FROM ai_runs LIMIT 1")
    assert cur.fetchone() == ("PENDING",)


def test_only_the_disposition_of_a_run_can_change(upgraded):
    _, cur = upgraded
    rid = _run(cur, output="original", audience="AUTHOR")
    who = str(uuid.uuid4())
    cur.execute(
        "UPDATE ai_runs SET disposition = 'EDITED', disposition_by = %s,"
        " disposition_at = now(), updated_at = now() WHERE id = %s",
        (who, str(rid)),
    )
    for column, value in (
        ("output", "changed"),
        ("status", "FAILED"),
        ("tokens_in", 5),
        ("created_at", "2020-01-01"),
        ("requester_id", who),
    ):
        with pytest.raises(psycopg2.errors.RaiseException, match="disposition"):
            cur.execute(
                f"UPDATE ai_runs SET {column} = %s WHERE id = %s", (value, str(rid))
            )
    with pytest.raises(psycopg2.errors.RaiseException):
        cur.execute("DELETE FROM ai_runs WHERE id = %s", (str(rid),))
    cur.execute("SELECT output, disposition FROM ai_runs WHERE id = %s", (str(rid),))
    assert cur.fetchone() == ("original", "EDITED")


def test_only_personal_runs_can_be_deleted(upgraded):
    """Deleting an account deletes its personal-mode runs (SPEC-identity R5);
    every other audience stays append-only."""
    _, cur = upgraded
    personal = _run(cur, audience="OWNER")
    for audience in ("STAFF", "AUTHOR", "REVIEWER"):
        rid = _run(cur, audience=audience)
        with pytest.raises(psycopg2.errors.RaiseException, match="never deleted"):
            cur.execute("DELETE FROM ai_runs WHERE id = %s", (str(rid),))
    cur.execute("DELETE FROM ai_runs WHERE id = %s", (str(personal),))
    assert cur.rowcount == 1


def test_review_comments_and_sections_link_to_runs_and_files(upgraded):
    _, cur = upgraded
    owner = _user(cur, "o@example.org")
    m = _manuscript(cur, owner)
    rid = _run(cur)
    cid = uuid.uuid4()
    cur.execute(
        "INSERT INTO review_comments (id, manuscript_id, comment_text, ai_run_id)"
        " VALUES (%s, %s, 'c', %s)",
        (str(cid), str(m), str(rid)),
    )
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        cur.execute(
            "UPDATE review_comments SET ai_run_id = %s WHERE id = %s",
            (str(uuid.uuid4()), str(cid)),
        )
    sid = _section(cur, m)
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        cur.execute(
            "UPDATE manuscript_sections SET file_id = %s WHERE id = %s",
            (str(uuid.uuid4()), str(sid)),
        )
    # Deleting a manuscript keeps its ledger rows (ids only, no foreign keys).
    cur.execute("UPDATE ai_runs SET disposition = 'KEPT' WHERE id = %s", (str(rid),))
    cur.execute("DELETE FROM manuscripts WHERE id = %s", (str(m),))
    cur.execute("SELECT count(*) FROM ai_runs WHERE id = %s", (str(rid),))
    assert cur.fetchone() == (1,)


# ── Downgrade ─────────────────────────────────────────────────────────────


def test_downgrade_and_upgrade_again(before):
    cfg, cur = before
    owner = _user(cur, "owner@example.org")
    m = _uploaded(cur, owner)
    _section(cur, m)
    command.upgrade(cfg, "head")
    _run(cur)
    _config(cur, journal=_journal(cur))  # journal keys can't survive a downgrade

    command.downgrade(cfg, BEFORE)
    assert not _exists(cur, "table", "ai_runs")
    for table, column in (
        ("ai_provider_configs", "journal_id"),
        ("ai_provider_configs", "is_default"),
        ("manuscript_sections", "file_id"),
        ("review_comments", "ai_run_id"),
    ):
        cur.execute(
            "SELECT 1 FROM information_schema.columns"
            " WHERE table_name = %s AND column_name = %s",
            (table, column),
        )
        assert cur.fetchone() is None, (table, column)
    cur.execute("SELECT count(*) FROM ai_provider_configs WHERE owner_id IS NULL")
    assert cur.fetchone() == (0,)
    cur.execute("SELECT count(*) FROM manuscript_sections")
    assert cur.fetchone() == (1,)

    command.upgrade(cfg, "head")
    cur.execute("SELECT count(*) FROM manuscript_sections WHERE file_id IS NOT NULL")
    assert cur.fetchone() == (1,)


async def test_create_all_databases_get_the_trigger(db_session):
    """The model attaches the same trigger, so create_all tests enforce it too."""
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    run = AIRun(
        assistant="PERSONAL_REVIEW",
        audience="OWNER",
        requester_type="USER",
        status="SUCCEEDED",
    )
    db_session.add(run)
    await db_session.commit()
    with pytest.raises(DBAPIError, match="disposition"):
        await db_session.execute(
            text("UPDATE ai_runs SET output = 'x' WHERE id = :id"), {"id": run.id}
        )
    await db_session.rollback()


def test_models_declare_the_same_constraints_and_indexes():
    names = {c.name for c in AIProviderConfig.__table__.constraints}
    assert "ck_ai_provider_configs_owner_or_journal" in names
    assert "uq_ai_provider_configs_journal_default" in {
        i.name for i in AIProviderConfig.__table__.indexes
    }
    assert AIProviderConfig.__table__.c.owner_id.nullable
    run_checks = {c.name for c in AIRun.__table__.constraints}
    assert {
        "ck_ai_runs_audience",
        "ck_ai_runs_requester_type",
        "ck_ai_runs_status",
        "ck_ai_runs_key_source",
        "ck_ai_runs_disposition",
    } <= run_checks
    assert not AIRun.__table__.foreign_keys  # ids only
    assert ManuscriptSection.__table__.c.file_id.nullable
    assert ReviewComment.__table__.c.ai_run_id.nullable
