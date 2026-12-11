"""
Every module's event types and handlers (SPEC-events R5), loaded once, the
first time the registry is read: a lookup of an unknown type, `handlers_for`
or `get_handler`. The API and the worker load them at start.

Not loaded when `app.events` is imported: a module's `events.py` imports
the registry, so loading everything then would run other modules' hooks
while that module is half-imported (they may read its names).
"""

from __future__ import annotations

import importlib

MODULES: tuple[str, ...] = (
    "app.ai_gateway.events",
    "app.apc.settings_events",
    "app.decisions.events",
    "app.decisions.hooks",
    "app.editorial_workflow.events",
    "app.editorial_workflow.hooks",
    "app.events.journal_access",
    "app.files.events",
    "app.indexing.deposit_events",
    "app.indexing.settings_events",
    "app.journal_setup.events",
    "app.ojs_import.events",
    "app.peer_review.events",
    "app.peer_review.hooks",
    "app.pool_connector.events",
    "app.pool_connector.hooks",
    "app.production.events",
    "app.publishing.events",
    "app.submissions.events",
    "app.submissions.hooks",
)

_state = {"loaded": False, "loading": False}


def load_modules() -> None:
    """Import every module above, once. A call made while they load (a
    handler checking its types) returns at once."""
    if _state["loaded"] or _state["loading"]:
        return
    _state["loading"] = True
    try:
        for name in MODULES:
            importlib.import_module(name)
        _state["loaded"] = True
    finally:
        _state["loading"] = False
