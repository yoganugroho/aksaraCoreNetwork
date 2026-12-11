"""
decisions event types (SPEC-decisions R4). Ids and the type only; the letter
stays in the decisions table. The editorial-workflow rows for decisions
don't emit, so this is the one event of a send.

Imported by `app.events` while editorial-workflow is still loading, so the
name and the types are spelled out here (the same as
`transitions.DECISION_SENT` and `catalog.TYPES`, which a test checks).
"""

from app.events.registry import UUID, enum_of, register_event_type

DECISION_SENT = "decisions.decision.sent"
TYPE_IDS = ("ACCEPT", "MINOR_REVISION", "MAJOR_REVISION", "REJECT")

register_event_type(
    DECISION_SENT,
    {"decision_id": UUID, "type": enum_of(*TYPE_IDS)},
    author_visible=True,
)
