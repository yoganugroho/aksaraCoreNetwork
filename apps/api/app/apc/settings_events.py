"""APC settings event: the changed field names, not their values."""

from app.events.registry import FIELD_NAMES, register_event_type

APC_SETTINGS_CHANGED = "apc.settings.changed"

register_event_type(APC_SETTINGS_CHANGED, {"fields": FIELD_NAMES})
