"""
submissions event types (SPEC-submissions R9). Ids and counts only, never
names, emails or manuscript text (SPEC-events R1).
"""

from app.events.registry import INT, UUID, register_event_type

MANUSCRIPT_CREATED = "submissions.manuscript.created"
CONTRIBUTORS_CHANGED = "submissions.contributors.changed"

register_event_type(MANUSCRIPT_CREATED, {"version_id": UUID}, author_visible=True)
register_event_type(CONTRIBUTORS_CHANGED, {"version_id": UUID, "count": INT})

MANUSCRIPT_SUBMITTED = "submissions.manuscript.submitted"
register_event_type(
    MANUSCRIPT_SUBMITTED, {"version_id": UUID, "number": INT}, author_visible=True
)

SUGGESTION_REVIEWED = "submissions.metadata.suggestion_reviewed"
register_event_type(
    SUGGESTION_REVIEWED, {"run_id": UUID, "kept": INT, "edited": INT, "discarded": INT}
)

COAUTHOR_CONFIRMED = "submissions.coauthor.confirmed"
COAUTHOR_DECLINED = "submissions.coauthor.declined"
register_event_type(COAUTHOR_CONFIRMED, {"contributor_id": UUID})
register_event_type(COAUTHOR_DECLINED, {"contributor_id": UUID})

MANUSCRIPT_WITHDRAWN = "submissions.manuscript.withdrawn"
VERSION_OPENED = "submissions.version.opened"
register_event_type(MANUSCRIPT_WITHDRAWN, {}, author_visible=True)
register_event_type(
    VERSION_OPENED, {"version_id": UUID, "number": INT}, author_visible=True
)
