"""ai-gateway event types (SPEC-ai-gateway R3). Ids only."""

from app.events.registry import UUID, register_event_type

PROVIDER_CONFIG_ADDED = "ai_gateway.provider_config.added"
PROVIDER_CONFIG_REMOVED = "ai_gateway.provider_config.removed"

register_event_type(PROVIDER_CONFIG_ADDED, {"config_id": UUID})
register_event_type(PROVIDER_CONFIG_REMOVED, {"config_id": UUID})
