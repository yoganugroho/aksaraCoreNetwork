"""
editorial-workflow event types for the R1 rows this module emits (decision 6:
rows owned by other modules keep those modules' names). Ids only.
"""

from app.events.registry import BOOL, USER_ID, register_event_type

DESK_REVIEW_STARTED = "editorial_workflow.desk_review.started"
DESK_REJECTED = "editorial_workflow.manuscript.desk_rejected"
RETURNED = "editorial_workflow.manuscript.returned"
REVIEW_STARTED = "editorial_workflow.review.started"
REVIEW_CLOSED = "editorial_workflow.review.closed"
REVIEW_REOPENED = "editorial_workflow.review.reopened"
REVIEW_SKIPPED = "editorial_workflow.review.skipped"

register_event_type(DESK_REVIEW_STARTED, {}, author_visible=True)
register_event_type(DESK_REJECTED, {}, author_visible=True)
register_event_type(RETURNED, {}, author_visible=True)
register_event_type(REVIEW_STARTED, {}, author_visible=True)
register_event_type(REVIEW_CLOSED, {}, author_visible=True)
register_event_type(REVIEW_REOPENED, {})
register_event_type(REVIEW_SKIPPED, {})

# R2: handling editors. Staff only.
EDITOR_ASSIGNED = "editorial_workflow.editor.assigned"
EDITOR_LEAD_CHANGED = "editorial_workflow.editor.lead_changed"
EDITOR_REMOVED = "editorial_workflow.editor.removed"

register_event_type(EDITOR_ASSIGNED, {"editor_id": USER_ID, "is_lead": BOOL})
register_event_type(EDITOR_LEAD_CHANGED, {"editor_id": USER_ID})
register_event_type(EDITOR_REMOVED, {"editor_id": USER_ID})
