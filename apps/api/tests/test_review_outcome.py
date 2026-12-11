"""
A review whose agents failed must not be stored as a successful review
with a fabricated recommendation. No DB, no LLM: the LLM call is patched.
"""
import uuid

import pytest

from app.services.review_agents.base import AgentResult, BaseReviewAgent
from app.workers import ai_tasks
from app.workers.ai_tasks import ReviewIncompleteError, _check_review_outcome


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
    monkeypatch.setattr(ai_tasks, "_publish_event", lambda job_id, kind, payload: events.append(kind))
    monkeypatch.setattr("app.services.rag_retrieval.retrieve_context", lambda **kwargs: "")

    with pytest.raises(ReviewIncompleteError):
        ai_tasks._run_multi_agent_review(
            job_id=str(uuid.uuid4()),
            manuscript_uuid=uuid.uuid4(),
            sections={"title": "T", "abstract": "A", "full_text": "Body text."},
            provider="openai",
            model="gpt-4o",
            api_key="revoked",
            base_url=None,
            owner_id=str(uuid.uuid4()),
            db=None,
        )
    assert "agent_started" in events  # the agents really ran and failed
