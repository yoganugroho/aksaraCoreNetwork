"""
The fake ARN answers only as ARN's contract says (task PC2). The contract is
a copy of ARN's pool-api.yaml; when ARN's repo sits next to this one, the
copy must be identical, so a contract change fails here first.
"""

from pathlib import Path

import pytest
import yaml
from fastapi.routing import APIRoute

from .fake_arn import FakeArn

FIXTURE = Path(__file__).parent / "fixtures" / "arn_pool_api.yaml"
ARN_COPY = (
    Path(__file__).resolve().parents[4]
    / "aksaraReviewerNetwork"
    / "docs"
    / "specs"
    / "pool-api.yaml"
)


def _contract() -> dict:
    return yaml.safe_load(FIXTURE.read_text())


def test_every_fake_route_is_in_the_contract():
    paths = _contract()["paths"]
    for route in FakeArn().app().routes:
        if not isinstance(route, APIRoute):
            continue
        path = route.path.removeprefix("/api/v1")
        assert path in paths, path
        for method in route.methods:
            assert method.lower() in paths[path], f"{method} {path}"


def test_the_ping_answer_matches_the_contract():
    schema = _contract()["components"]["schemas"]["PingResponse"]
    assert set(schema["required"]) == {"journal_name", "journal_country"}


@pytest.mark.skipif(not ARN_COPY.exists(), reason="ARN's repo isn't next to this one")
@pytest.mark.skipif(
    not ARN_COPY.exists(),
    reason="aksaraReviewerNetwork isn't checked out next to this repo",
)
def test_the_copy_is_arns_current_contract():
    assert FIXTURE.read_text() == ARN_COPY.read_text()
