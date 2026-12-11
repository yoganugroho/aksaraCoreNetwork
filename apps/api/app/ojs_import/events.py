"""ojs-import event types (SPEC-ojs-import R6). Ids only."""

from app.events.registry import UUID, register_event_type

RUN_FINISHED = "ojs_import.run.finished"

register_event_type(RUN_FINISHED, {"run_id": UUID})
