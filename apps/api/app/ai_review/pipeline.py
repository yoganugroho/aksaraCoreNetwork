"""
A Review Run's agents: five specialists, then the meta-reviewer that turns
their results into one recommendation.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.ai_gateway import gateway
from app.ai_gateway.keys import Key
from app.ai_review import progress
from app.ai_review.agents import (
    ComplianceAgent,
    DomainExpertAgent,
    MetaReviewerAgent,
    MethodologyAgent,
    ScopeAgent,
    WritingAgent,
)
from app.ai_review.base import AgentResult
from app.ai_review.prompt_injection_guard import sanitize_section_text
from app.services import rag_retrieval

logger = logging.getLogger(__name__)

VALID_RECOMMENDATIONS = ("accept", "minor_revision", "major_revision", "reject")


class ReviewIncompleteError(RuntimeError):
    """The agents did not produce a usable review; the job must not succeed."""


def _check_review_outcome(specialist_results: list, meta_result) -> str:
    """
    Decide whether a multi-agent run produced a usable review.

    Returns the meta-reviewer's validated recommendation. Raises
    ReviewIncompleteError if the meta-reviewer failed or returned no valid
    recommendation, or if a majority of the specialist agents failed.
    A minority of failed specialists is tolerated and recorded in `_agents`.
    """
    failed = [r for r in specialist_results if r.error]
    if len(failed) * 2 > len(specialist_results):
        details = "; ".join(f"{r.agent_name}: {r.error}" for r in failed)
        raise ReviewIncompleteError(
            f"{len(failed)} of {len(specialist_results)} review agents failed ({details})"
        )
    if meta_result.error:
        raise ReviewIncompleteError(f"Meta-reviewer failed: {meta_result.error}")

    recommendation = meta_result.raw_output.get("recommendation")
    if recommendation not in VALID_RECOMMENDATIONS:
        raise ReviewIncompleteError(
            f"Meta-reviewer returned no valid recommendation (got {recommendation!r})"
        )
    return recommendation


def run_agents(
    db: Session,
    job_id: str,
    manuscript_id: str,
    sections: dict[str, str],
    key: Key,
    owner_id: str,
    guideline_text: str | None = None,
    framework_text: str | None = None,
) -> tuple[dict[str, Any], list[AgentResult]]:
    """
    Orchestrate all 5 specialized agents + meta-reviewer.
    Publishes SSE events to Redis after each agent completes.

    Returns the final synthesized result dict and each agent's result.
    """
    full_text = sections.get("full_text", "")

    agent_classes = [
        ScopeAgent,
        MethodologyAgent,
        WritingAgent,
        ComplianceAgent,
        DomainExpertAgent,
    ]

    completed_results = []
    total_agents = len(agent_classes) + 1  # +1 for meta

    progress.publish(
        job_id,
        "review_started",
        {
            "total_agents": total_agents,
            "manuscript_id": manuscript_id,
        },
    )

    for idx, AgentClass in enumerate(agent_classes):
        agent = AgentClass(key)

        progress.publish(
            job_id,
            "agent_started",
            {
                "agent": agent.name,
                "agent_role": agent.role,
                "step": idx + 1,
                "total": total_agents,
            },
        )

        # Retrieve RAG context for this agent. Not on a journal's manuscript:
        # the knowledge base is the owner's personal one.
        rag_context = ""
        try:
            if gateway.current().journal_id is None:
                rag_context = rag_retrieval.retrieve_context(
                    db=db,
                    owner_id=owner_id,
                    query=f"{agent.role}: {sections.get('abstract', '')[:300]}",
                    provider=key.provider,
                    model=key.model,
                    api_key=key.api_key,
                    base_url=key.base_url,
                )
        except Exception as e:
            logger.warning(f"[{job_id}] RAG retrieval failed for {agent.name}: {e}")
        if framework_text and AgentClass is DomainExpertAgent:
            framework = sanitize_section_text(framework_text)
            rag_context = f"{framework}\n\n{rag_context}".strip()

        # Run agent
        result = agent.run(
            sections=sections,
            rag_context=rag_context or None,
            full_text=full_text,
            validate_evidence=True,
        )

        completed_results.append(result)

        # Publish agent completion event
        progress.publish(
            job_id,
            "agent_completed",
            {
                "agent": result.agent_name,
                "agent_role": result.agent_role,
                "step": idx + 1,
                "total": total_agents,
                "summary": result.summary[:300],
                "score": result.score,
                "comment_count": len(result.comments),
                "error": result.error,
                "grounding_score": (
                    result.validation_report.grounding_score
                    if result.validation_report
                    else None
                ),
            },
        )

    # Meta-reviewer synthesis
    progress.publish(
        job_id,
        "agent_started",
        {
            "agent": "meta_reviewer_agent",
            "agent_role": "Meta-Reviewer (Editorial Decision)",
            "step": total_agents,
            "total": total_agents,
        },
    )

    meta_agent = MetaReviewerAgent(key)
    agent_summaries = rag_retrieval.format_agent_summaries_for_meta(completed_results)
    # Inject guideline text into summaries if provided
    if guideline_text:
        agent_summaries = (
            f"## Journal Guidelines\n{guideline_text[:1000]}\n\n" + agent_summaries
        )

    meta_result = meta_agent.run(
        sections=sections,
        rag_context=agent_summaries,
        full_text=full_text,
        validate_evidence=False,  # Meta-reviewer works on summaries, not raw text
    )
    specialist_results = list(completed_results)
    completed_results.append(meta_result)

    progress.publish(
        job_id,
        "agent_completed",
        {
            "agent": meta_result.agent_name,
            "agent_role": meta_result.agent_role,
            "step": total_agents,
            "total": total_agents,
            "summary": meta_result.summary[:300],
            "score": meta_result.score,
            "recommendation": meta_result.raw_output.get("recommendation"),
            "error": meta_result.error,
        },
    )

    # Never store a fabricated decision: raise so the job is marked FAILED
    recommendation = _check_review_outcome(specialist_results, meta_result)

    # Build final result dict (compatible with legacy format + new fields)
    meta_raw = meta_result.raw_output
    final_result = {
        # Legacy fields (preserve backward compat with existing AIJob.result consumers)
        "title": sections.get("title", meta_raw.get("title", "")),
        "summary": {
            "objective_methodology_findings": meta_result.summary,
            "main_contribution": meta_raw.get("recommendation_justification", ""),
        },
        "recommendation": recommendation,
        "recommendation_justification": meta_raw.get(
            "recommendation_justification", ""
        ),
        "required_revisions": meta_raw.get("required_revisions", []),
        "major_comments": [
            c.content for c in meta_result.comments if c.comment_type == "major"
        ],
        "minor_comments": [
            c.content for c in meta_result.comments if c.comment_type == "minor"
        ],
        "scores": meta_raw.get("scores", {}),
        # New multi-agent fields
        "_multi_agent": True,
        "_agents": [
            {
                "name": r.agent_name,
                "role": r.agent_role,
                "summary": r.summary,
                "score": r.score,
                "comment_count": len(r.comments),
                "grounding_score": (
                    r.validation_report.grounding_score if r.validation_report else None
                ),
                "error": r.error,
            }
            for r in completed_results
        ],
    }

    return final_result, completed_results
