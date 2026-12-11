"""
The anonymity suite's guard (SPEC-peer-review R6; task P6): a reviewer route
or a reviewer-facing notification type that isn't in
app/peer_review/registry.py fails the build, so it can't skip the suite.
No database.
"""

from app.main import create_app
from app.notifications.types import REGISTRY
from app.peer_review import registry


def _tagged(tag: str) -> set[tuple[str, str]]:
    paths = create_app().openapi()["paths"]
    return {
        (method.upper(), path)
        for path, ops in paths.items()
        for method, op in ops.items()
        if tag in op.get("tags", [])
    }


def test_every_route_tagged_reviewer_is_registered():
    assert _tagged("reviewer") == registry.REVIEWER_ROUTES


def test_shared_routes_exist_and_are_not_tagged_reviewer():
    every = set().union(
        *(
            {(m.upper(), p) for m in ops}
            for p, ops in create_app().openapi()["paths"].items()
        )
    )
    assert every >= registry.SHARED_ROUTES
    assert not registry.SHARED_ROUTES & registry.REVIEWER_ROUTES


def test_every_reviewer_facing_notification_type_is_registered():
    marked = {t for t, spec in REGISTRY.items() if spec.reviewer_facing}
    assert marked == registry.NOTIFICATION_TYPES
