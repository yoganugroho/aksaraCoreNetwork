"""
`feature_reviewer_pool` (SPEC-pool-connector R1, criterion 1; task PC1): off
by default, and every pool route is 404 while it's off. No database needed.
"""

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.core.config import Settings, settings
from app.main import create_app
from app.pool_connector.flag import require_pool
from app.routers import pool_connector


def test_off_by_default():
    assert Settings.model_fields["feature_reviewer_pool"].default is False


@pytest.fixture
def probe():
    """A route put on the pool router for the test, and an app built with
    it, as each later task's routes will be."""

    @pool_connector.router.get("/pool/_probe")
    def _probe() -> dict:
        return {"ok": True}

    yield TestClient(create_app())
    pool_connector.router.routes.pop()


def test_a_pool_route_is_404_while_the_flag_is_off(probe, monkeypatch):
    monkeypatch.setattr(settings, "feature_reviewer_pool", False)
    assert probe.get("/pool/_probe").status_code == 404


def test_a_pool_route_answers_with_the_flag_on(probe, monkeypatch):
    monkeypatch.setattr(settings, "feature_reviewer_pool", True)
    response = probe.get("/pool/_probe")
    assert (response.status_code, response.json()) == (200, {"ok": True})


def test_every_pool_route_carries_the_flag_check():
    """Each route tagged pool-connector, however it was added, depends on
    `require_pool`; one without it would answer with the flag off."""
    for route in create_app().routes:
        if isinstance(route, APIRoute) and "pool-connector" in route.tags:
            calls = {d.call for d in route.dependant.dependencies}
            assert require_pool in calls, route.path
