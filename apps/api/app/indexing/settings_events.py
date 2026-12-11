"""indexing settings event (tasks/indexing X9): the changed field names,
never their values (a secret's name only says it changed)."""

from app.events.registry import FIELD_NAMES, register_event_type

SETTINGS_CHANGED = "indexing.settings.changed"

register_event_type(SETTINGS_CHANGED, {"fields": FIELD_NAMES})
