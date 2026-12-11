"""
Event handlers (SPEC-events R5).

A handler is a sync function `fn(db, event)` registered under a stable name
for one or more event types. emit() writes one outbox row per matching
handler; the `events` worker runs it after commit, at least once and in no
guaranteed order, so a handler must be safe to run twice for the same event.
Its database writes go through `db` and commit together with the outbox row.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.events.modules import load_modules
from app.events.registry import get_event_type
from app.models.domain_event import DomainEvent

HandlerFn = Callable[[Session, DomainEvent], None]


@dataclass(frozen=True)
class Handler:
    # Stored in event_outbox.handler; renaming one orphans its pending rows.
    name: str
    types: frozenset[str]
    fn: HandlerFn


_HANDLERS: dict[str, Handler] = {}


def register_handler(name: str, types: Iterable[str], fn: HandlerFn) -> Handler:
    if name in _HANDLERS:
        raise ValueError(f"Event handler {name!r} is already registered")
    type_names = frozenset(get_event_type(t).name for t in types)
    handler = Handler(name, type_names, fn)
    _HANDLERS[name] = handler
    return handler


def handlers_for(type_name: str) -> list[Handler]:
    load_modules()
    return [h for h in _HANDLERS.values() if type_name in h.types]


def get_handler(name: str) -> Handler | None:
    load_modules()
    return _HANDLERS.get(name)
