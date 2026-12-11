"""
BaseReviewAgent — abstract base class for all specialized review agents.

Each agent:
  - Receives manuscript sections + optional RAG context
  - Returns a structured AgentResult with typed comments
  - Evidence is validated post-generation before the result is stored
"""

from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from app.services.review_agents.evidence_validator import (
    EvidenceValidationReport,
    validate_agent_evidence,
)
from app.services.review_agents.prompt_injection_guard import (
    sanitize_section_text,
    sanitize_user_comment,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class ReviewComment:
    """A single structured review comment produced by an agent."""

    comment_type: str  # major | minor | suggestion | strength
    section: str  # which manuscript section this targets
    content: str  # the actual comment text
    evidence_quote: str | None = None  # direct quote from manuscript (grounding)
    severity: str = "medium"  # critical | high | medium | low | info
    actionable: bool = True


@dataclass
class AgentResult:
    """Complete output from one review agent."""

    agent_name: str
    agent_role: str
    summary: str
    comments: list[ReviewComment] = field(default_factory=list)
    score: float | None = None  # 0.0–10.0 domain-specific score
    score_label: str | None = None  # e.g. "Methodology Score"
    raw_output: dict[str, Any] = field(default_factory=dict)
    validation_report: EvidenceValidationReport | None = None
    hitl_pending: bool = False  # True if awaiting human review
    error: str | None = None


# ---------------------------------------------------------------------------
# BaseReviewAgent
# ---------------------------------------------------------------------------


class BaseReviewAgent(ABC):
    """
    Abstract base class for all ReviewerIntel review agents.

    Subclasses must implement:
        - system_prompt: str property
        - output_schema: dict property (JSON schema for expected output)
        - parse_output(raw: dict) -> AgentResult
    """

    def __init__(
        self,
        provider: str,
        model: str,
        api_key: str,
        base_url: str | None = None,
    ) -> None:
        self.provider = provider
        self.model = model
        self.api_key = api_key
        self.base_url = base_url

    # ---- Abstract interface ------------------------------------------------

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique agent name, e.g. 'scope_agent'."""

    @property
    @abstractmethod
    def role(self) -> str:
        """Human-readable role description."""

    @property
    @abstractmethod
    def system_prompt(self) -> str:
        """System prompt that defines this agent's persona and task."""

    @abstractmethod
    def _build_user_prompt(
        self,
        sections: dict[str, str],
        rag_context: str | None,
        hitl_instruction: str | None,
    ) -> str:
        """Build the user-turn prompt for this agent."""

    @abstractmethod
    def _parse_response(self, raw: dict[str, Any]) -> AgentResult:
        """Parse the raw JSON response dict into an AgentResult."""

    # ---- Concrete helpers --------------------------------------------------

    def _call_llm(self, user_prompt: str) -> dict[str, Any]:
        """Call the configured AI provider and return parsed JSON dict."""
        from app.workers.ai_tasks import _get_ai_response  # noqa: PLC0415

        response_text, _, _ = _get_ai_response(
            prompt=user_prompt,
            provider=self.provider,
            model=self.model,
            api_key=self.api_key,
            base_url=self.base_url,
        )

        try:
            return json.loads(response_text)
        except json.JSONDecodeError:
            # Try to extract JSON from markdown code block
            match = re.search(
                r"```(?:json)?\s*(\{.*?\})\s*```", response_text, re.DOTALL
            )
            if match:
                return json.loads(match.group(1))
            # Last resort: extract bare JSON object
            match = re.search(r"\{.*\}", response_text, re.DOTALL)
            if match:
                return json.loads(match.group())
            raise ValueError(
                f"[{self.name}] LLM returned non-JSON output: {response_text[:300]}"
            )

    def _sanitize_sections(self, sections: dict[str, str]) -> dict[str, str]:
        """Apply prompt injection sanitization to all section texts."""
        return {k: sanitize_section_text(v) for k, v in sections.items()}

    # ---- Main entry point --------------------------------------------------

    def run(
        self,
        sections: dict[str, str],
        rag_context: str | None = None,
        hitl_instruction: str | None = None,
        full_text: str | None = None,
        validate_evidence: bool = True,
    ) -> AgentResult:
        """
        Execute this agent's review.

        Args:
            sections: Manuscript sections dict (title, abstract, methodology, …).
            rag_context: Retrieved KB passages (already formatted).
            hitl_instruction: Human reviewer note to inject into prompt.
            full_text: Full manuscript text for evidence validation.
            validate_evidence: Whether to run citation grounding validation.

        Returns:
            AgentResult (with validation_report attached if validate_evidence).
        """
        logger.info(f"[{self.name}] Starting review")

        # Sanitize inputs
        safe_sections = self._sanitize_sections(sections)
        safe_hitl = (
            sanitize_user_comment(hitl_instruction) if hitl_instruction else None
        )

        try:
            user_prompt = self._build_user_prompt(safe_sections, rag_context, safe_hitl)
            raw = self._call_llm(user_prompt)
            result = self._parse_response(raw)
        except Exception as exc:
            logger.exception(f"[{self.name}] Agent failed: {exc}")
            return AgentResult(
                agent_name=self.name,
                agent_role=self.role,
                summary=f"Agent failed: {exc}",
                error=str(exc),
            )

        # Evidence validation
        if validate_evidence and full_text and result.comments:
            comment_texts = [c.content for c in result.comments if c.content]
            report = validate_agent_evidence(
                agent_name=self.name,
                comments=comment_texts,
                full_manuscript_text=full_text,
            )
            result.validation_report = report
            logger.info(
                f"[{self.name}] Evidence grounding: "
                f"{report.grounding_score:.0%} "
                f"({report.verified_count}/{report.total_citations})"
            )

        logger.info(f"[{self.name}] Done: {len(result.comments)} comments")
        return result
