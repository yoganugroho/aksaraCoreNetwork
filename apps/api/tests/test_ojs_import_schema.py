"""
The ojs-import schema (tasks/ojs-import OI1): `import_runs` and
`import_items`, on a database built by Alembic. Shares acnetwork_migtest with
the other migration tests.
"""

import json
import uuid

import psycopg2
import pytest

from alembic import command

from . import test_publishing_schema as _publishing
from .test_membership_migration import _user
from .test_notifications_migration import _exists

before = _publishing.before  # the shared migration-test fixture
world = _publishing.world

BEFORE_OI1 = "b7e2c4a9d158"  # deposit attempts


def _run(w, status="PARSING", **kw):
    rid = uuid.uuid4()
    cols = {
        "id": str(rid),
        "journal_id": str(w.journal),
        "status": status,
        "file_key": "imports/export.xml",
        **kw,
    }
    names = ", ".join(cols)
    marks = ", ".join(["%s"] * len(cols))
    w.cur.execute(
        f"INSERT INTO import_runs ({names}) VALUES ({marks})", list(cols.values())
    )
    return rid


def _item(w, ojs_type="ARTICLE", ojs_id="17", **kw):
    iid = uuid.uuid4()
    cols = {
        "id": str(iid),
        "journal_id": str(w.journal),
        "ojs_type": ojs_type,
        "ojs_id": ojs_id,
        **kw,
    }
    names = ", ".join(cols)
    marks = ", ".join(["%s"] * len(cols))
    w.cur.execute(
        f"INSERT INTO import_items ({names}) VALUES ({marks})", list(cols.values())
    )
    return iid


# ── import_runs ───────────────────────────────────────────────────────────


def test_run_statuses_and_defaults(world):
    for status in ("PARSING", "READY", "IMPORTING", "CHECKING", "DONE", "FAILED"):
        _run(world, status=status)
    with pytest.raises(psycopg2.errors.CheckViolation):
        _run(world, status="QUEUED")


def test_run_columns(world):
    manager = _user(world.cur, "manager@example.org")
    rid = _run(
        world,
        ojs_version="3.3.0.14",
        created_by=str(manager),
        confirmed_by=str(manager),
        confirmed_at="2026-11-19T10:00:00Z",
        report=json.dumps({"articles": {"to_import": 50}}),
    )
    world.cur.execute(
        "SELECT report, fills, created_at IS NOT NULL FROM import_runs WHERE id = %s",
        (str(rid),),
    )
    assert world.cur.fetchone() == ({"articles": {"to_import": 50}}, {}, True)
    # A user who leaves doesn't take the run with them
    world.cur.execute("DELETE FROM users WHERE id = %s", (str(manager),))
    world.cur.execute(
        "SELECT created_by, confirmed_by FROM import_runs WHERE id = %s", (str(rid),)
    )
    assert world.cur.fetchone() == (None, None)


def test_a_run_needs_its_file(world):
    with pytest.raises(psycopg2.errors.NotNullViolation):
        _run(world, file_key=None)


# ── import_items ──────────────────────────────────────────────────────────


def test_item_points_at_what_it_became(world):
    a = _publishing._article(world, source="OJS_IMPORT", status="PUBLISHED")
    rid = _run(world)
    iid = _item(
        world,
        article_id=str(a),
        run_id=str(rid),
        ojs_url="https://old.example.org/index.php/j/article/view/17",
        imported_updated_at="2026-11-19T10:00:00Z",
        check_result=json.dumps({"differences": []}),
    )
    _item(world, ojs_type="ISSUE", ojs_id="3", issue_id=str(world.issue))
    for kw in (
        {"ojs_type": "ARTICLE"},  # no article
        {"ojs_type": "ISSUE"},  # no issue
        {"ojs_type": "ARTICLE", "issue_id": str(world.issue)},  # wrong one
        {"ojs_type": "ISSUE", "article_id": str(a)},
        {"ojs_type": "ARTICLE", "article_id": str(a), "issue_id": str(world.issue)},
        {"ojs_type": "GALLEY", "article_id": str(a)},
    ):
        with pytest.raises(psycopg2.errors.CheckViolation):
            _item(world, ojs_id=str(uuid.uuid4()), **kw)
    world.cur.execute("SELECT fills FROM import_items WHERE id = %s", (str(iid),))
    assert world.cur.fetchone() == ({},)
    # Deleting the run keeps the item (it is the link back to OJS)
    world.cur.execute("DELETE FROM import_runs WHERE id = %s", (str(rid),))
    world.cur.execute("SELECT run_id FROM import_items WHERE id = %s", (str(iid),))
    assert world.cur.fetchone() == (None,)


def test_one_item_per_ojs_object_per_journal(world):
    a = _publishing._article(world, source="OJS_IMPORT", status="PUBLISHED")
    b = _publishing._article(world, source="OJS_IMPORT", status="PUBLISHED")
    _item(world, article_id=str(a))
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _item(world, article_id=str(b))  # same OJS article id
    _item(world, ojs_id="18", article_id=str(b))
    _item(world, ojs_type="ISSUE", ojs_id="17", issue_id=str(world.issue))


def test_imported_articles_and_issues_cant_be_deleted(world):
    a = _publishing._article(world, source="OJS_IMPORT", status="PUBLISHED")
    other = _publishing._issue(world, number="2")
    _item(world, article_id=str(a))
    _item(world, ojs_type="ISSUE", ojs_id="3", issue_id=str(other))
    with pytest.raises(psycopg2.errors.RestrictViolation):
        world.cur.execute("DELETE FROM articles WHERE id = %s", (str(a),))
    with pytest.raises(psycopg2.errors.RestrictViolation):
        world.cur.execute("DELETE FROM issues WHERE id = %s", (str(other),))


def test_downgrade_and_upgrade_again(world):
    command.downgrade(world.cfg, BEFORE_OI1)
    for table in ("import_runs", "import_items"):
        assert not _exists(world.cur, "table", table)
    command.upgrade(world.cfg, "head")
    assert _exists(world.cur, "table", "import_items")
