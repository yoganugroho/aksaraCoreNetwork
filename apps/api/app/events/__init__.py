"""Domain-event log (SPEC-events): register types, then emit() in a transaction."""

from app.events.handlers import Handler, register_handler
from app.events.modules import load_modules
from app.events.registry import (
    BOOL,
    FIELD_NAMES,
    INT,
    TIMESTAMP,
    USER_ID,
    UUID,
    EventPayloadError,
    EventType,
    Kind,
    UnknownEventTypeError,
    enum_of,
    get_event_type,
    register_event_type,
)
from app.events.service import Actor, emit

__all__ = [
    "BOOL",
    "FIELD_NAMES",
    "INT",
    "TIMESTAMP",
    "USER_ID",
    "UUID",
    "Actor",
    "EventPayloadError",
    "EventType",
    "Handler",
    "Kind",
    "UnknownEventTypeError",
    "emit",
    "enum_of",
    "get_event_type",
    "load_modules",
    "register_handler",
    "register_event_type",
]
