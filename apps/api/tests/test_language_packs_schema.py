"""
The language-pack migration (tasks/web-i18n L3, L4): `language_packs` and
`users.ui_language`, up and down, on a database built by Alembic. Shares
acnetwork_migtest with the other migration tests.
"""

from alembic import command

from . import test_submissions_migration as _submissions
from .test_notifications_migration import _exists

before = _submissions.before

BEFORE = "c4f8a2d6e391"  # ojs import


def _column(cur, table, column):
    cur.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s",
        (table, column),
    )
    return cur.fetchone() is not None


def test_up_down_and_up(before):
    cfg, cur = before
    command.upgrade(cfg, "head")
    assert _exists(cur, "table", "language_packs")
    assert _column(cur, "users", "ui_language")
    command.downgrade(cfg, BEFORE)
    assert not _exists(cur, "table", "language_packs")
    assert not _column(cur, "users", "ui_language")
    command.upgrade(cfg, "head")
    assert _exists(cur, "table", "language_packs")
