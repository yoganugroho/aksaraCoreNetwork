"""
The production states and file stages (tasks/production T1) on a database
built by Alembic. Shares acnetwork_migtest with the other migration tests.
"""

import psycopg2
import pytest

from alembic import command

from . import test_submissions_migration as _submissions

# The submissions migration tests' fixtures and helper
before, upgraded = _submissions.before, _submissions.upgraded
_manuscript = _submissions._manuscript

NEW_STATES = ["IN_COPYEDIT", "IN_PRODUCTION", "SCHEDULED", "PUBLISHED"]
BEFORE_T1 = "a7d3e9c1b452"


@pytest.mark.parametrize("state", NEW_STATES)
def test_new_states_are_allowed(upgraded, state):
    _, cur, owner, journal = upgraded
    _manuscript(cur, owner, journal, state)


def test_file_stages_exist(upgraded):
    _, cur, _owner, _journal = upgraded
    cur.execute("SELECT unnest(enum_range(NULL::file_stage_enum))::text")
    stages = {row[0] for row in cur.fetchall()}
    assert {"COPYEDIT", "GALLEY"} <= stages


def test_downgrade_refuses_while_a_manuscript_is_in_production(upgraded):
    cfg, cur, owner, journal = upgraded
    m = _manuscript(cur, owner, journal, "IN_COPYEDIT")
    with pytest.raises(RuntimeError, match="production state"):
        command.downgrade(cfg, BEFORE_T1)

    cur.execute(
        "UPDATE manuscripts SET editorial_state = 'ACCEPTED' WHERE id = %s", (str(m),)
    )
    command.downgrade(cfg, BEFORE_T1)
    with pytest.raises(psycopg2.errors.CheckViolation):
        _manuscript(cur, owner, journal, "IN_COPYEDIT")
