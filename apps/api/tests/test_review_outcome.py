"""
A review whose agents failed must not be stored as a successful review
with a fabricated recommendation. No DB, no LLM: the LLM call is patched.
"""
import uuid

import pytest

from app.ai_gateway.keys import Key
from app.models.ai_run import KeySource
from app.ai_review.base import AgentResult, BaseReviewAgent
from app.ai_review import progress
from app.ai_review.pipeline import (
    ReviewIncompleteError,
    _check_review_outcome,
    run_agents,
)


def _result(name: str, error: str | None = None, recommendation: str | None = None):
    raw = {"recommendation": recommendation} if recommendation else {}
    return AgentResult(
        agent_name=name, agent_role=name, summary="", error=error, raw_output=raw
    )


SPECIALISTS = ["scope", "methodology", "writing", "compliance", "domain"]


def test_all_agents_ok_returns_recommendation():
    specialists = [_result(n) for n in SPECIALISTS]
    meta = _result("meta", recommendation="minor_revision")
    assert _check_review_outcome(specialists, meta) == "minor_revision"


def test_minority_of_specialists_failing_is_tolerated():
    specialists = [_result(n, error="timeout" if i < 2 else None) for i, n in enumerate(SPECIALISTS)]
    meta = _result("meta", recommendation="accept")
    assert _check_review_outcome(specialists, meta) == "accept"


def test_majority_of_specialists_failing_raises():
    specialists = [_result(n, error="401 invalid key" if i < 3 else None) for i, n in enumerate(SPECIALISTS)]
    meta = _result("meta", recommendation="accept")
    with pytest.raises(ReviewIncompleteError, match="3 of 5"):
        _check_review_outcome(specialists, meta)


def test_meta_reviewer_error_raises():
    specialists = [_result(n) for n in SPECIALISTS]
    meta = _result("meta", error="rate limited")
    with pytest.raises(ReviewIncompleteError, match="Meta-reviewer failed"):
        _check_review_outcome(specialists, meta)


@pytest.mark.parametrize("recommendation", [None, "", "definitely_accept"])
def test_missing_or_invalid_recommendation_raises(recommendation):
    specialists = [_result(n) for n in SPECIALISTS]
    meta = _result("meta")
    meta.raw_output = {"recommendation": recommendation}
    with pytest.raises(ReviewIncompleteError, match="no valid recommendation"):
        _check_review_outcome(specialists, meta)


def test_pipeline_with_revoked_key_fails_instead_of_major_revision(monkeypatch):
    """End to end through the orchestrator: every LLM call fails."""

    def failing_llm(self, user_prompt):
        raise RuntimeError("401: invalid API key")

    events = []
    monkeypatch.setattr(BaseReviewAgent, "_call_llm", failing_llm)
    monkeypatch.setattr(progress, "publish", lambda job_id, kind, payload: events.append(kind))
    monkeypatch.setattr("app.services.rag_retrieval.retrieve_context", lambda **kwargs: "")

    with pytest.raises(ReviewIncompleteError):
        run_agents(
            db=None,
            job_id=str(uuid.uuid4()),
            manuscript_id=str(uuid.uuid4()),
            sections={"title": "T", "abstract": "A", "full_text": "Body text."},
            key=Key("openai", "gpt-4o", "revoked", None, KeySource.USER),
            owner_id=str(uuid.uuid4()),
        )
    assert "agent_started" in events  # the agents really ran and failed
