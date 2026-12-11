"""
ORM model sanity checks — no database required.
"""
from sqlalchemy.orm import configure_mappers

import app.models  # noqa: F401  (registers every mapper)


def test_all_mappers_configure():
    """Every relationship must resolve; a failure here 500s every DB query."""
    configure_mappers()
