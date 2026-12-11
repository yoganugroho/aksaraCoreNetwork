"""
files, manuscript_versions and manuscripts.journal_id (SPEC-files R1, R6;
task F1), on a database built by Alembic and seeded with Phase 0 rows before
the upgrade, so the backfill itself is tested. Shares acnetwork_migtest with
test_membership_migration.
"""

import uuid

import psycopg2
import pytest

from alembic import command
from alembic.config import Config
from app.core.config import settings
from app.models import File, Manuscript, ManuscriptVersion

from .conftest import _PG_HOST, _PG_PASS, _PG_PORT, _PG_USER
from .test_membership_migration import DB_NAME, _connect, _journal, _user
from .test_migrations import API_ROOT
from .test_notifications_migration import _exists

BEFORE = "a1d7c3e95b40"  # head before the files migration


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


def _manuscript(cur, owner, filename="paper.pdf", size=1234):
    mid = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscripts (id, owner_id, file_path, original_filename,"
        " file_size_bytes, status) VALUES (%s, %s, %s, %s, %s, 'UPLOADED')",
        (str(mid), str(owner), f"manuscripts/{owner}/{mid}/{filename}", filename, size),
    )
    return mid


def _version(cur, manuscript, number=1):
    vid = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscript_versions (id, manuscript_id, number) VALUES (%s, %s, %s)",
        (str(vid), str(manuscript), number),
    )
    return vid


def _file(cur, manuscript, version, stage="SUBMISSION", component=None):
    fid = uuid.uuid4()
    cur.execute(
        "INSERT INTO files (id, manuscript_id, version_id, stage, component,"
        " storage_key, original_filename) VALUES (%s, %s, %s, %s, %s, 'k', 'f.pdf')",
        (str(fid), str(manuscript), str(version), stage, component),
    )
    return fid


@pytest.fixture
def upgraded(before):
    """Head, with one user and one manuscript made after the upgrade."""
    cfg, cur = before
    command.upgrade(cfg, "head")
    owner = _user(cur, "owner@example.org")
    return cfg, cur, owner


# ── Backfill (criterion 7, first half) ────────────────────────────────────


def test_backfill_gives_every_manuscript_version_1_and_one_file(before, capsys):
    cfg, cur = before
    ada = _user(cur, "ada@example.org")
    bob = _user(cur, "bob@example.org")
    seeded = {
        _manuscript(cur, ada, "first.pdf", 100): (ada, "first.pdf", 100),
        _manuscript(cur, ada, "second draft.pdf", None): (
            ada,
            "second draft.pdf",
            None,
        ),
        _manuscript(cur, bob, "bob.pdf", 5_000_000): (bob, "bob.pdf", 5_000_000),
    }

    command.upgrade(cfg, "head")

    cur.execute("SELECT manuscript_id, number, submitted_at FROM manuscript_versions")
    versions = cur.fetchall()
    assert sorted(str(v[0]) for v in versions) == sorted(str(m) for m in seeded)
    assert all(
        number == 1 and submitted_at is None for _, number, submitted_at in versions
    )

    cur.execute(
        "SELECT f.manuscript_id, v.manuscript_id, v.number, f.stage, f.component,"
        " f.storage_key, m.file_path, f.original_filename, f.size_bytes, f.media_type,"
        " f.uploaded_by, f.sha256, f.frozen_at, f.anon_status, f.created_at = m.created_at"
        " FROM files f JOIN manuscript_versions v ON v.id = f.version_id"
        " JOIN manuscripts m ON m.id = f.manuscript_id"
    )
    rows = cur.fetchall()
    assert len(rows) == 3
    for row in rows:
        (mid, v_mid, number, stage, component, key, path, name, size, media) = row[:10]
        uploaded_by, sha256, frozen_at, anon_status, same_created = row[10:]
        owner, filename, expected_size = seeded[uuid.UUID(str(mid))]
        assert str(v_mid) == str(mid) and number == 1
        assert (stage, component) == ("SUBMISSION", "MANUSCRIPT")
        assert key == path  # stored objects aren't moved
        assert (name, size, media) == (filename, expected_size, "application/pdf")
        assert str(uploaded_by) == str(owner)
        assert (sha256, frozen_at, anon_status) == (None, None, None)
        assert same_created

    cur.execute("SELECT count(*) FROM manuscripts WHERE journal_id IS NOT NULL")
    assert cur.fetchone() == (0,)
    # The migration prints both counts and they match.
    assert "3 manuscripts: 3 versions, 3 files" in capsys.readouterr().out


def test_upgrade_of_an_empty_database(before, capsys):
    cfg, cur = before
    command.upgrade(cfg, "head")
    cur.execute("SELECT count(*) FROM files")
    assert cur.fetchone() == (0,)
    assert "0 manuscripts: 0 versions, 0 files" in capsys.readouterr().out


# ── Constraints ───────────────────────────────────────────────────────────


def test_component_only_on_submission_files(upgraded):
    _, cur, owner = upgraded
    m = _manuscript(cur, owner)
    v = _version(cur, m)
    for component in ("MANUSCRIPT", "BLINDED_MANUSCRIPT", "TITLE_PAGE", None):
        _file(cur, m, v, "SUBMISSION", component)
    for stage in (
        "SUPPLEMENT",
        "REVIEW_COPY",
        "REVIEW_ATTACHMENT",
        "DECISION_ATTACHMENT",
        # M2 (production T1)
        "COPYEDIT",
        "GALLEY",
    ):
        _file(cur, m, v, stage)
        with pytest.raises(psycopg2.errors.CheckViolation):
            _file(cur, m, v, stage, "MANUSCRIPT")
    with pytest.raises(psycopg2.errors.InvalidTextRepresentation):
        _file(cur, m, v, "NOT_A_STAGE")
    with pytest.raises(psycopg2.errors.InvalidTextRepresentation):
        _file(cur, m, v, "SUBMISSION", "COVER_LETTER")


def test_version_number_is_unique_per_manuscript_and_positive(upgraded):
    _, cur, owner = upgraded
    m, other = _manuscript(cur, owner), _manuscript(cur, owner)
    _version(cur, m, 1)
    _version(cur, m, 2)
    _version(cur, other, 1)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _version(cur, m, 2)
    with pytest.raises(psycopg2.errors.CheckViolation):
        _version(cur, other, 0)


def test_anon_status_values_and_derived_from(upgraded):
    _, cur, owner = upgraded
    m = _manuscript(cur, owner)
    v = _version(cur, m)
    source = _file(cur, m, v, "SUBMISSION", "BLINDED_MANUSCRIPT")
    copy = _file(cur, m, v, "REVIEW_COPY")
    for status in ("NOT_REQUIRED", "PENDING", "CLEAN", "HITS", "NOT_SCANNED", "FAILED"):
        cur.execute(
            "UPDATE files SET anon_status = %s, derived_from_id = %s WHERE id = %s",
            (status, str(source), str(copy)),
        )
    with pytest.raises(psycopg2.errors.InvalidTextRepresentation):
        cur.execute(
            "UPDATE files SET anon_status = 'MAYBE' WHERE id = %s", (str(copy),)
        )
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        cur.execute(
            "UPDATE files SET derived_from_id = %s WHERE id = %s",
            (str(uuid.uuid4()), str(copy)),
        )


def test_deleting_a_manuscript_removes_its_versions_and_files(upgraded):
    """Personal-mode delete keeps working, derived copies included."""
    _, cur, owner = upgraded
    m, kept = _manuscript(cur, owner), _manuscript(cur, owner)
    v = _version(cur, m)
    source = _file(cur, m, v, "SUBMISSION", "MANUSCRIPT")
    copy = _file(cur, m, v, "REVIEW_COPY")
    cur.execute(
        "UPDATE files SET derived_from_id = %s WHERE id = %s", (str(source), str(copy))
    )
    kept_file = _file(cur, kept, _version(cur, kept))

    cur.execute("DELETE FROM manuscripts WHERE id = %s", (str(m),))
    cur.execute("SELECT id FROM files")
    assert [str(r[0]) for r in cur.fetchall()] == [str(kept_file)]
    cur.execute("SELECT count(*) FROM manuscript_versions")
    assert cur.fetchone() == (1,)


def test_manuscript_journal_id_is_a_nullable_foreign_key(upgraded):
    _, cur, owner = upgraded
    m = _manuscript(cur, owner)
    journal = _journal(cur)
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        cur.execute(
            "UPDATE manuscripts SET journal_id = %s, editorial_state = 'SUBMITTED' WHERE id = %s",
            (str(uuid.uuid4()), str(m)),
        )
    cur.execute(
        "UPDATE manuscripts SET journal_id = %s, editorial_state = 'SUBMITTED' WHERE id = %s",
        (str(journal), str(m)),
    )
    # A journal that has manuscripts can't be deleted from under them.
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        cur.execute("DELETE FROM journals WHERE id = %s", (str(journal),))


# ── Downgrade ─────────────────────────────────────────────────────────────


def test_downgrade_and_upgrade_again(before):
    cfg, cur = before
    owner = _user(cur, "owner@example.org")
    m = _manuscript(cur, owner, "kept.pdf", 42)
    command.upgrade(cfg, "head")

    command.downgrade(cfg, BEFORE)
    for table in ("files", "manuscript_versions"):
        assert not _exists(cur, "table", table)
    for enum in ("file_stage_enum", "file_component_enum", "file_anon_status_enum"):
        assert not _exists(cur, "type", enum)
    cur.execute(
        "SELECT 1 FROM information_schema.columns"
        " WHERE table_name = 'manuscripts' AND column_name = 'journal_id'"
    )
    assert cur.fetchone() is None
    # The Phase 0 columns were never touched.
    cur.execute(
        "SELECT original_filename, file_size_bytes FROM manuscripts WHERE id = %s",
        (str(m),),
    )
    assert cur.fetchone() == ("kept.pdf", 42)

    command.upgrade(cfg, "head")
    cur.execute("SELECT count(*) FROM files WHERE manuscript_id = %s", (str(m),))
    assert cur.fetchone() == (1,)


def test_models_declare_the_same_constraints_and_indexes():
    """create_all-built test databases must match migrated ones."""
    file_constraints = {c.name for c in File.__table__.constraints}
    assert "ck_files_component_only_on_submission" in file_constraints
    assert {"ix_files_manuscript_id", "ix_files_version_id"} <= {
        i.name for i in File.__table__.indexes
    }
    version_constraints = {c.name for c in ManuscriptVersion.__table__.constraints}
    assert {
        "uq_manuscript_versions_manuscript_number",
        "ck_manuscript_versions_number_positive",
    } <= version_constraints
    assert "ix_manuscripts_journal_id" in {i.name for i in Manuscript.__table__.indexes}
    assert Manuscript.__table__.c.journal_id.nullable
