"""
Any module's events or hooks can be imported first (SPEC-events R5). Each
case runs in a fresh interpreter, since the import order is what's tested:
importing `app.publishing.events` first used to fail, because `app.events`
loaded indexing's handlers while publishing's types weren't registered yet.
"""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.events.modules import MODULES

API = Path(__file__).resolve().parents[1]

# After importing `first`, look up a type of every module and all handlers
PROBE = """
import importlib, json, sys
importlib.import_module(sys.argv[1])
from app.events import handlers, registry
handlers.handlers_for("publishing.article.published")
print(json.dumps({
    "types": sorted(registry._REGISTRY),
    "handlers": sorted(handlers._HANDLERS),
}))
"""


def _run(first: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", PROBE, first],
        cwd=API,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.fixture(scope="module")
def runs():
    firsts = ["app.events", *MODULES]
    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(zip(firsts, pool.map(_run, firsts), strict=True))


def test_every_module_can_be_imported_first(runs):
    failed = {
        m: r.stderr.strip().splitlines()[-1:] for m, r in runs.items() if r.returncode
    }
    assert failed == {}


def test_every_order_registers_the_same(runs):
    full = json.loads(runs["app.events"].stdout.strip().splitlines()[-1])
    assert "publishing.article.published" in full["types"]
    assert "indexing.crossref_deposit" in full["handlers"]
    for first, r in runs.items():
        assert json.loads(r.stdout.strip().splitlines()[-1]) == full, first
