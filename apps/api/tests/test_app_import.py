"""
The app must build. slowapi's @limiter.limit wraps endpoints, so a router
using `from __future__ import annotations` has its string annotations
resolved against slowapi's globals and create_app() fails at import.
"""
from fastapi.testclient import TestClient


def test_app_builds_and_serves_health():
    from app.main import create_app

    resp = TestClient(create_app()).get("/health")
    assert resp.status_code == 200
