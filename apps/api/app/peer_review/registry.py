"""
Every path a reviewer or invitee reaches (SPEC-peer-review R6; domain-model
leak paths 1, 4, 5 and 7). The anonymity suite in tests/anonymity/ calls each
route here and renders each notification type here, in double-blind with a
canary author, and fails if one is not covered. A meta-test fails when a
route tagged `reviewer` or a notification type marked `reviewer_facing`
is missing from these lists, so a new reviewer path can't skip the suite.
"""

from app.notifications.types import NotificationType
from app.pool_connector.schemas_listing import Listing

# The routes in app/routers/reviewer_portal.py (tag `reviewer`), as
# (method, path) the way the OpenAPI document spells them.
REVIEWER_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/review-invitations/peek"),
        ("POST", "/review-invitations/accept"),
        ("POST", "/review-invitations/register"),
        ("POST", "/review-invitations/decline"),
        ("GET", "/reviews/assignments"),
        ("GET", "/reviews/assignments/{assignment_id}"),
        ("PUT", "/reviews/assignments/{assignment_id}/review"),
        ("POST", "/reviews/assignments/{assignment_id}/attachments"),
        ("POST", "/reviews/assignments/{assignment_id}/submit"),
        ("POST", "/reviews/assignments/{assignment_id}/assistant"),
        ("GET", "/reviews/assignments/{assignment_id}/assistant"),
        (
            "PUT",
            "/reviews/assignments/{assignment_id}/assistant/comments/{comment_id}",
        ),
    }
)

# Routes of other modules a reviewer also calls. Each one decides by the
# caller's viewer role, so the suite checks what a reviewer gets from it.
SHARED_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/files/{file_id}/download"),
        ("GET", "/files/download/{token}"),
        ("GET", "/notifications"),
        # No reviewer view yet: a reviewer gets 404 (events R6 read rule
        # ReviewerView is checked by the suite directly).
        ("GET", "/manuscripts/{manuscript_id}/timeline"),
    }
)

ROUTES = REVIEWER_ROUTES | SHARED_ROUTES

# Sent to invitees and reviewers; their context comes from the reviewer
# schema, never the manuscript (leak path 5).
NOTIFICATION_TYPES: frozenset[NotificationType] = frozenset(
    {
        NotificationType.PEER_REVIEW_INVITATION,
        NotificationType.PEER_REVIEW_INVITATION_REMINDER,
        NotificationType.PEER_REVIEW_REVIEW_REMINDER,
        NotificationType.PEER_REVIEW_ROUND_CLOSED,
        NotificationType.DECISIONS_OUTCOME,
    }
)

# What leaves the install about a manuscript under review, to another
# service. The pool connector's listing to ARN (SPEC-pool-connector R7):
# tests/anonymity/test_pool_listing.py checks no canary author or journal
# name is in any request it makes.
OUTBOUND_SCHEMAS: frozenset[type] = frozenset({Listing})
