"""
Event type registry (SPEC-events R2).

A type must be registered before it can be emitted. The registration lists
every payload key with its kind; payloads hold ids and listed values only
(R1), never names, emails or free text. Each module registers its types in
its own events.py.
"""

from __future__ import annotations

import enum
import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Any

_TYPE_NAME = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
_FIELD_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


class UnknownEventTypeError(LookupError):
    pass


class EventPayloadError(ValueError):
    pass


@dataclass(frozen=True)
class Kind:
    """A payload value kind: checks a value and turns it into JSON."""

    name: str
    check: Callable[[Any], bool]
    to_json: Callable[[Any], Any] = lambda v: v


def _is_field_names(v: Any) -> bool:
    return isinstance(v, list | tuple) and all(
        isinstance(f, str) and _FIELD_NAME.match(f) for f in v
    )


UUID = Kind("uuid", lambda v: isinstance(v, uuid.UUID), str)
# A users.id: staff readers get the name next to it (resolved at read time)
USER_ID = Kind("user_id", lambda v: isinstance(v, uuid.UUID), str)
INT = Kind("int", lambda v: isinstance(v, int) and not isinstance(v, bool))
BOOL = Kind("bool", lambda v: isinstance(v, bool))
TIMESTAMP = Kind(
    "timestamp",
    lambda v: isinstance(v, datetime) and v.tzinfo is not None,
    lambda v: v.isoformat(),
)
# Names of changed fields, e.g. ["title", "issn_print"]
FIELD_NAMES = Kind("field_names", _is_field_names, list)


def _enum_value(v: Any) -> Any:
    return v.value if isinstance(v, enum.Enum) else v


def enum_of(*values: str | enum.Enum) -> Kind:
    """A value from a fixed list. Enum members are stored by value."""
    allowed = frozenset(_enum_value(v) for v in values)
    return Kind(
        f"enum({', '.join(sorted(allowed))})",
        lambda v: isinstance(_enum_value(v), str) and _enum_value(v) in allowed,
        _enum_value,
    )


@dataclass(frozen=True)
class EventType:
    name: str
    payload: Mapping[str, Kind]
    # Shown in the author's timeline (R6)
    author_visible: bool = False
    # Payload key holding a review assignment id; the reviewer view uses it
    assignment_key: str | None = None


_REGISTRY: dict[str, EventType] = {}


def register_event_type(
    name: str,
    payload: Mapping[str, Kind],
    *,
    author_visible: bool = False,
    assignment_key: str | None = None,
) -> EventType:
    if not _TYPE_NAME.match(name):
        raise ValueError(
            f"Event type {name!r} must be <module>.<entity>.<verb>, "
            "lowercase with underscores"
        )
    if name in _REGISTRY:
        raise ValueError(f"Event type {name!r} is already registered")
    if assignment_key is not None and payload.get(assignment_key) is not UUID:
        raise ValueError(
            f"assignment_key {assignment_key!r} must be a uuid payload key"
        )
    etype = EventType(
        name, MappingProxyType(dict(payload)), author_visible, assignment_key
    )
    _REGISTRY[name] = etype
    return etype


def get_event_type(name: str) -> EventType:
    if name not in _REGISTRY:
        # Its module may not be loaded yet (app.events.modules)
        from app.events.modules import load_modules

        load_modules()
    try:
        return _REGISTRY[name]
    except KeyError:
        raise UnknownEventTypeError(f"Event type {name!r} is not registered") from None


def build_payload(etype: EventType, payload: Mapping[str, Any]) -> dict[str, Any]:
    """Check every key and value against the type; return the JSON form."""
    unlisted = set(payload) - set(etype.payload)
    if unlisted:
        raise EventPayloadError(
            f"{etype.name}: unlisted payload keys {sorted(unlisted)}"
        )
    missing = set(etype.payload) - set(payload)
    if missing:
        raise EventPayloadError(f"{etype.name}: missing payload keys {sorted(missing)}")
    out = {}
    for key, kind in etype.payload.items():
        value = payload[key]
        if not kind.check(value):
            raise EventPayloadError(
                f"{etype.name}: payload key {key!r} must be {kind.name}, got {value!r}"
            )
        out[key] = kind.to_json(value)
    return out
