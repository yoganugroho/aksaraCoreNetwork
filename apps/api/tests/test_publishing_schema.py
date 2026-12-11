"""
The publishing schema (tasks/publishing PB1; SPEC-publishing, m2-domain-model
decisions 2-4), on a database built by Alembic. Shares acnetwork_migtest with
the other migration tests.
"""

import uuid

import psycopg2
import pytest

from alembic import command

from . import test_submissions_migration as _submissions
from .test_membership_migration import _journal, _user
from .test_notifications_migration import _exists

before = _submissions.before  # the shared migration-test fixture

BEFORE_PB1 = "d8f3a1c6e270"  # production


class World:
    pass


@pytest.fixture
def world(before):
    cfg, cur = before
    command.upgrade(cfg, "head")
    w = World()
    w.cfg, w.cur = cfg, cur
    w.author = _user(cur, "author@example.org")
    w.journal = _journal(cur)
    w.m = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscripts (id, owner_id, journal_id, editorial_state, file_path,"
        " original_filename, status)"
        " VALUES (%s, %s, %s, 'IN_PRODUCTION', '', '', 'UPLOADED')",
        (str(w.m), str(w.author), str(w.journal)),
    )
    w.v = uuid.uuid4()
    cur.execute(
        "INSERT INTO manuscript_versions (id, manuscript_id, number, submitted_at)"
        " VALUES (%s, %s, 1, now())",
        (str(w.v), str(w.m)),
    )
    w.issue = _issue(w)
    return w


def _issue(w, volume=1, number="1", status="DRAFT", published=False):
    iid = uuid.uuid4()
    w.cur.execute(
        "INSERT INTO issues (id, journal_id, volume, number, year, status, published_at)"
        f" VALUES (%s, %s, %s, %s, 2026, %s, {'now()' if published else 'NULL'})",
        (str(iid), str(w.journal), volume, number, status),
    )
    return iid


def _article(w, source="MANUAL", status="SCHEDULED", **kw):
    aid = uuid.uuid4()
    cols = {
        "id": str(aid),
        "journal_id": str(w.journal),
        "issue_id": str(kw.pop("issue", w.issue)),
        "source": source,
        "status": status,
        "manuscript_id": str(w.m) if source == "EDITORIAL" else None,
        **kw,
    }
    if status in ("PUBLISHED", "WITHDRAWN"):
        cols.setdefault("published_at", "2026-11-18T00:00:00Z")
    names = ", ".join(cols)
    marks = ", ".join(["%s"] * len(cols))
    w.cur.execute(
        f"INSERT INTO articles ({names}) VALUES ({marks})", list(cols.values())
    )
    return aid


def _file(w, stage="GALLEY", article=None, manuscript=True):
    fid = uuid.uuid4()
    w.cur.execute(
        "INSERT INTO files (id, manuscript_id, version_id, article_id, stage,"
        " storage_key, original_filename) VALUES (%s, %s, %s, %s, %s, 'k', 'g.pdf')",
        (
            str(fid),
            str(w.m) if manuscript else None,
            str(w.v) if manuscript else None,
            article and str(article),
            stage,
        ),
    )
    return fid


# ── Issues ────────────────────────────────────────────────────────────────


def test_issue_rules(world):
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _issue(world)  # same volume and number
    _issue(world, number="2")
    _issue(world, volume=None, number="Special")
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _issue(world, volume=None, number="Special")  # NULLS NOT DISTINCT
    with pytest.raises(psycopg2.errors.CheckViolation):
        _issue(world, number="3", status="PUBLISHED")  # needs published_at
    with pytest.raises(psycopg2.errors.CheckViolation):
        _issue(world, number="4", published=True)  # a draft has none
    _issue(world, number="5", status="PUBLISHED", published=True)


# ── Articles ──────────────────────────────────────────────────────────────


def test_article_rules(world):
    for kw in (
        {"source": "BLOG"},
        {"status": "DRAFT"},
        {"source": "EDITORIAL", "manuscript_id": None},  # editorial needs it
        {"status": "PUBLISHED", "published_at": None},
        {"status": "WITHDRAWN"},  # needs a reason
        {"status": "WITHDRAWN", "withdrawn_reason": "  "},
        {"withdrawn_reason": "x"},  # only when withdrawn
        {"article_number": "e123", "first_page": "1"},  # one or the other
    ):
        with pytest.raises(psycopg2.errors.CheckViolation):
            _article(world, **kw)
    # A manual article never points at a manuscript
    with pytest.raises(psycopg2.errors.CheckViolation):
        _article(world, manuscript_id=str(world.m))
    _article(world, status="WITHDRAWN", withdrawn_reason="Duplicate publication")
    _article(world, article_number="e123")
    _article(world, first_page="12", last_page="30", article_type="Research article")


def test_one_article_per_manuscript_and_dois_ignore_case(world):
    _article(world, source="EDITORIAL", doi="10.1234/ABC.1")
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _article(world, source="EDITORIAL")
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _article(world, doi="10.1234/abc.1")
    _article(world, doi="10.1234/abc.2")


def test_a_published_manuscript_cant_be_deleted(world):
    _article(world, source="EDITORIAL", status="PUBLISHED")
    with pytest.raises(psycopg2.errors.RestrictViolation):
        world.cur.execute("DELETE FROM manuscripts WHERE id = %s", (str(world.m),))


def test_an_issue_with_articles_cant_be_deleted(world):
    _article(world)
    with pytest.raises(psycopg2.errors.RestrictViolation):
        world.cur.execute("DELETE FROM issues WHERE id = %s", (str(world.issue),))


# ── The snapshot rows ─────────────────────────────────────────────────────


def test_contributors_affiliations_texts_references(world):
    a = _article(world)
    cur = world.cur
    cid = uuid.uuid4()
    insert = (
        "INSERT INTO article_contributors (id, article_id, position, display_name,"
        " orcid_id) VALUES (%s, %s, %s, %s, %s)"
    )
    cur.execute(insert, (str(cid), str(a), 1, "Ada Author", "0000-0002-1825-0097"))
    with pytest.raises(psycopg2.errors.UniqueViolation):
        cur.execute(insert, (str(uuid.uuid4()), str(a), 1, "Twin", None))
    with pytest.raises(psycopg2.errors.CheckViolation):
        cur.execute(
            insert, (str(uuid.uuid4()), str(a), 2, "Bad", "https://orcid.org/x")
        )
    cur.execute(
        "SELECT column_name FROM information_schema.columns"
        " WHERE table_name = 'article_contributors' AND column_name = 'email'"
    )
    assert cur.fetchone() is None  # no email on the public record
    cur.execute(
        "INSERT INTO article_contributor_affiliations (id, contributor_id, position,"
        " name, ror_id) VALUES (%s, %s, 1, 'University of Somewhere', '02mhbdp94')",
        (str(uuid.uuid4()), str(cid)),
    )

    text = (
        "INSERT INTO article_texts (id, article_id, language, title, machine_translated,"
        " approved_at) VALUES (%s, %s, %s, 'T', %s, %s)"
    )
    cur.execute(text, (str(uuid.uuid4()), str(a), "en", False, None))
    with pytest.raises(psycopg2.errors.UniqueViolation):
        cur.execute(text, (str(uuid.uuid4()), str(a), "en", False, None))
    with pytest.raises(psycopg2.errors.CheckViolation):
        # approval is only for a machine-translated text
        cur.execute(text, (str(uuid.uuid4()), str(a), "id", False, "2026-11-18"))
    cur.execute(text, (str(uuid.uuid4()), str(a), "id", True, None))

    ref = (
        "INSERT INTO article_references (id, article_id, position, raw)"
        " VALUES (%s, %s, %s, %s)"
    )
    cur.execute(ref, (str(uuid.uuid4()), str(a), 1, "Doe J. (2020) A paper."))
    with pytest.raises(psycopg2.errors.CheckViolation):
        cur.execute(ref, (str(uuid.uuid4()), str(a), 2, " "))

    cur.execute("DELETE FROM articles WHERE id = %s", (str(a),))
    for table in (
        "article_contributors",
        "article_contributor_affiliations",
        "article_texts",
        "article_references",
    ):
        cur.execute(f"SELECT count(*) FROM {table}")
        assert cur.fetchone() == (0,), table


# ── Galleys and files.article_id (files M2 delta 2) ───────────────────────


def test_a_file_belongs_to_a_manuscript_or_an_article(world):
    a = _article(world)
    _file(world)  # editorial galley: manuscript and version
    _file(world, article=a, manuscript=False)  # hand-entered galley
    for kw in (
        {"manuscript": False},  # neither
        {"article": a},  # both
        {"stage": "COPYEDIT", "article": a, "manuscript": False},  # galleys only
    ):
        with pytest.raises(psycopg2.errors.CheckViolation):
            _file(world, **kw)


def test_article_galleys(world):
    a = _article(world)
    f = _file(world)
    link = "INSERT INTO article_galleys (id, article_id, file_id) VALUES (%s, %s, %s)"
    world.cur.execute(link, (str(uuid.uuid4()), str(a), str(f)))
    with pytest.raises(psycopg2.errors.UniqueViolation):
        world.cur.execute(link, (str(uuid.uuid4()), str(a), str(f)))
    world.cur.execute("SELECT label FROM article_galleys")
    assert world.cur.fetchone() == ("PDF",)
    # Deleting a manual article removes its own galley file row too
    own = _file(world, article=a, manuscript=False)
    world.cur.execute("DELETE FROM articles WHERE id = %s", (str(a),))
    world.cur.execute("SELECT count(*) FROM files WHERE id = %s", (str(own),))
    assert world.cur.fetchone() == (0,)


def test_downgrade_and_upgrade_again(world):
    command.downgrade(world.cfg, BEFORE_PB1)
    for table in ("issues", "articles", "article_galleys", "article_texts"):
        assert not _exists(world.cur, "table", table)
    world.cur.execute(
        "SELECT is_nullable FROM information_schema.columns"
        " WHERE table_name = 'files' AND column_name = 'manuscript_id'"
    )
    assert world.cur.fetchone() == ("NO",)
    command.upgrade(world.cfg, "head")
    assert _exists(world.cur, "table", "articles")
