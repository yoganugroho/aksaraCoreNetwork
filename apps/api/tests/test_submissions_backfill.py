"""
The Phase 0 backfill (SPEC-submissions R10, task S3) on a database built by
Alembic and seeded just before it, with the odd author shapes Phase 0 AI
extraction can leave. Shares acnetwork_migtest with the other migration tests.
"""

import json
import uuid

import pytest

from alembic import command
from alembic.config import Config
from app.core.config import settings

from .conftest import _PG_HOST, _PG_PASS, _PG_PORT, _PG_USER
from .test_membership_migration import DB_NAME, _connect, _journal, _user
from .test_migrations import API_ROOT

BEFORE = "d4a7c2e9b815"  # the submissions schema, before the backfill

ODD_AUTHORS = [
    {
        "name": " Ada Lovelace ",
        "email": "ada@example.org",
        "affiliation": "Caltech",
        "orcid": "https://orcid.org/0000-0002-1825-0097",
    },
    "Charles Babbage",
    {"email": "nameless@example.org"},
    {"name": "   "},
    {"name": "Bad iD", "orcid": "1234-5678"},
    {"name": "Extra keys", "email": "not-an-email", "role": "PI", "x": [1]},
    42,
]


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


def _manuscript(
    cur, owner, journal=None, authors=None, title=None, abstract=None, keywords=None
):
    mid = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscripts (id, owner_id, journal_id, editorial_state, authors, title,"
        " abstract, keywords, file_path, original_filename, status)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'k', 'p.pdf', 'UPLOADED')",
        (
            str(mid),
            str(owner),
            journal and str(journal),
            "SUBMITTED" if journal else None,
            None if authors is None else json.dumps(authors),
            title,
            abstract,
            None if keywords is None else json.dumps(keywords),
        ),
    )
    cur.execute(
        "INSERT INTO manuscript_versions (id, manuscript_id, number) VALUES (%s, %s, 1)",
        (str(uuid.uuid4()), str(mid)),
    )
    return mid


def _contributors(cur, manuscript):
    cur.execute(
        "SELECT c.position, c.display_name, c.email, c.orcid_id, c.orcid_verified,"
        " a.name FROM contributors c"
        " LEFT JOIN contributor_affiliations a ON a.contributor_id = c.id"
        " WHERE c.manuscript_id = %s ORDER BY c.position",
        (str(manuscript),),
    )
    return cur.fetchall()


def test_authors_become_contributors_in_order(before, capsys):
    cfg, cur = before
    owner = _user(cur, "owner@example.org")
    m = _manuscript(cur, owner, authors=ODD_AUTHORS)

    command.upgrade(cfg, "head")

    assert _contributors(cur, m) == [
        (1, "Ada Lovelace", "ada@example.org", "0000-0002-1825-0097", False, "Caltech"),
        (2, "Charles Babbage", None, None, False, None),
        (3, "Bad iD", None, None, False, None),
        (4, "Extra keys", None, None, False, None),
    ]
    out = capsys.readouterr().out
    assert "1 manuscripts with authors → 4 contributors" in out
    assert "3 entries without a name skipped, 1 invalid ORCID iDs dropped" in out


def test_texts_take_the_journal_language_or_und(before):
    cfg, cur = before
    owner, journal = _user(cur, "owner@example.org"), _journal(cur)
    cur.execute(
        "UPDATE journals SET primary_language = 'id' WHERE id = %s", (str(journal),)
    )
    personal = _manuscript(
        cur, owner, title="T", abstract="A", keywords=[" k1 ", "", 3, "k2"]
    )
    in_journal = _manuscript(cur, owner, journal, title="Judul")
    bare = _manuscript(cur, owner)

    command.upgrade(cfg, "head")

    cur.execute(
        "SELECT manuscript_id, language, title, abstract, keywords FROM manuscript_texts"
    )
    texts = {str(r[0]): r[1:] for r in cur.fetchall()}
    assert texts == {
        str(personal): ("und", "T", "A", ["k1", "k2"]),
        str(in_journal): ("id", "Judul", None, None),
    }
    assert str(bare) not in texts


def test_journal_version_1_is_marked_submitted(before, capsys):
    cfg, cur = before
    owner, journal = _user(cur, "owner@example.org"), _journal(cur)
    personal = _manuscript(cur, owner)
    in_journal = _manuscript(cur, owner, journal)

    command.upgrade(cfg, "head")

    cur.execute(
        "SELECT v.manuscript_id, v.submitted_at = m.created_at FROM manuscript_versions v"
        " JOIN manuscripts m ON m.id = v.manuscript_id"
    )
    marked = {str(r[0]): r[1] for r in cur.fetchall()}
    assert marked == {str(personal): None, str(in_journal): True}
    assert "1 versions marked submitted" in capsys.readouterr().out


def test_authors_that_arent_a_list_are_left_alone(before):
    cfg, cur = before
    owner = _user(cur, "owner@example.org")
    m = _manuscript(cur, owner, authors={"name": "Not a list"})
    command.upgrade(cfg, "head")
    assert _contributors(cur, m) == []


def test_a_second_run_adds_nothing(before, capsys):
    cfg, cur = before
    owner, journal = _user(cur, "owner@example.org"), _journal(cur)
    _manuscript(cur, owner, journal, authors=["A", "B"], title="T")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, BEFORE)  # a no-op for the data
    capsys.readouterr()

    command.upgrade(cfg, "head")

    for table, expected in (("contributors", 2), ("manuscript_texts", 1)):
        cur.execute(f"SELECT count(*) FROM {table}")
        assert cur.fetchone() == (expected,)
    assert "0 manuscripts with authors → 0 contributors" in capsys.readouterr().out


def test_empty_database(before, capsys):
    cfg, _ = before
    command.upgrade(cfg, "head")
    assert "0 texts rows; 0 versions marked submitted" in capsys.readouterr().out
