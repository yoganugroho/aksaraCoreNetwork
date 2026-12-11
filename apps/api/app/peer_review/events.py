"""
peer-review event types (SPEC-peer-review). Ids and counts only. Round
events are staff-only; the author's timeline shows the workflow's
"review started" and "review closed" instead.
"""

from app.events.registry import INT, UUID, enum_of, register_event_type

ROUND_STARTED = "peer_review.round.started"
ROUND_CLOSED = "peer_review.round.closed"
ROUND_REOPENED = "peer_review.round.reopened"

register_event_type(
    ROUND_STARTED,
    {
        "round_id": UUID,
        "number": INT,
        "blind_mode": enum_of("SINGLE_BLIND", "DOUBLE_BLIND"),
    },
)
register_event_type(ROUND_CLOSED, {"round_id": UUID, "number": INT, "reviews": INT})
register_event_type(ROUND_REOPENED, {"round_id": UUID, "number": INT})

# One per assignment step. `assignment_key` lets the reviewer's timeline show
# only their own assignment (SPEC-events R6).
ASSIGNMENT_INVITED = "peer_review.assignment.invited"
ASSIGNMENT_ACCEPTED = "peer_review.assignment.accepted"
ASSIGNMENT_DECLINED = "peer_review.assignment.declined"
ASSIGNMENT_CANCELLED = "peer_review.assignment.cancelled"
ASSIGNMENT_EXTENDED = "peer_review.assignment.extended"
# An invitation nobody answered in time (R3)
ASSIGNMENT_EXPIRED = "peer_review.assignment.expired"

for _type in (
    ASSIGNMENT_INVITED,
    ASSIGNMENT_ACCEPTED,
    ASSIGNMENT_DECLINED,
    ASSIGNMENT_CANCELLED,
    ASSIGNMENT_EXTENDED,
    ASSIGNMENT_EXPIRED,
):
    register_event_type(_type, {"assignment_id": UUID}, assignment_key="assignment_id")

REVIEW_SUBMITTED = "peer_review.review.submitted"
register_event_type(
    REVIEW_SUBMITTED, {"assignment_id": UUID}, assignment_key="assignment_id"
)

# A pool reviewer's submitted review reopened for its one replacement
# (SPEC-pool-connector R5)
REVIEW_REOPENED = "peer_review.review.reopened"
register_event_type(
    REVIEW_REOPENED, {"assignment_id": UUID}, assignment_key="assignment_id"
)
