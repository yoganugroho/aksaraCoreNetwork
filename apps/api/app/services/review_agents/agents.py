"""
Agent implementations for ReviewerIntel multi-agent peer review pipeline.

Agents:
  - ScopeAgent        — relevance and scope to field/journal
  - MethodologyAgent  — methodology rigor and reproducibility
  - WritingAgent      — clarity, language, and structure
  - ComplianceAgent   — ethics, data availability, conflict of interest
  - DomainExpertAgent — domain-specific criteria from KB/framework
  - MetaReviewerAgent — synthesizes all agents into a final decision
"""

from __future__ import annotations

from typing import Any

from app.ai_gateway.prompts import get_prompt
from app.services.review_agents.base import AgentResult, BaseReviewAgent, ReviewComment

# ---------------------------------------------------------------------------
# Helper: parse comment list from a raw JSON list
# ---------------------------------------------------------------------------


def _parse_comment_list(
    raw_list: list[Any],
    default_section: str,
    default_type: str,
) -> list[ReviewComment]:
    """Converts a list of dicts (or strings) into ReviewComment objects."""
    comments = []
    for item in raw_list or []:
        if isinstance(item, str):
            comments.append(
                ReviewComment(
                    comment_type=default_type,
                    section=default_section,
                    content=item,
                    severity="medium",
                )
            )
        elif isinstance(item, dict):
            comments.append(
                ReviewComment(
                    comment_type=item.get("type", default_type),
                    section=item.get("section", default_section),
                    content=item.get("content", str(item)),
                    evidence_quote=item.get("evidence_quote"),
                    severity=item.get("severity", "medium"),
                    actionable=item.get("actionable", True),
                )
            )
    return comments


# ---------------------------------------------------------------------------
# 1. Scope Agent
# ---------------------------------------------------------------------------


class ScopeAgent(BaseReviewAgent):
    """Evaluates manuscript relevance, novelty, and fit for the target journal."""

    @property
    def name(self) -> str:
        return "scope_agent"

    @property
    def role(self) -> str:
        return "Scope & Novelty Reviewer"

    @property
    def system_prompt(self) -> str:
        return get_prompt("review.scope_agent").text

    def _build_user_prompt(
        self,
        sections: dict[str, str],
        rag_context: str | None,
        hitl_instruction: str | None,
    ) -> str:
        kb_block = f"\n## Knowledge Base Context\n{rag_context}" if rag_context else ""
        hitl_block = (
            f"\n## Human Reviewer Note\n{hitl_instruction}" if hitl_instruction else ""
        )
        return f"""Evaluate the scope and novelty of this manuscript.
{kb_block}{hitl_block}

## Title
{sections.get('title', 'Unknown')}

## Abstract
{sections.get('abstract', 'Not provided')}

## Introduction
{sections.get('introduction', 'Not provided')[:4000]}

Return JSON:
{{
  "summary": "2-3 sentence scope assessment",
  "score": 7.5,
  "comments": [
    {{
      "type": "major|minor|suggestion|strength",
      "section": "abstract|introduction|scope",
      "content": "Comment text...",
      "evidence_quote": "Direct quote from manuscript if applicable",
      "severity": "critical|high|medium|low|info"
    }}
  ]
}}"""

    def _parse_response(self, raw: dict[str, Any]) -> AgentResult:
        return AgentResult(
            agent_name=self.name,
            agent_role=self.role,
            summary=raw.get("summary", ""),
            score=raw.get("score"),
            score_label="Scope & Novelty Score",
            comments=_parse_comment_list(raw.get("comments", []), "scope", "major"),
            raw_output=raw,
        )


# ---------------------------------------------------------------------------
# 2. Methodology Agent
# ---------------------------------------------------------------------------


class MethodologyAgent(BaseReviewAgent):
    """Evaluates research methodology, data quality, and reproducibility."""

    @property
    def name(self) -> str:
        return "methodology_agent"

    @property
    def role(self) -> str:
        return "Methodology & Rigor Reviewer"

    @property
    def system_prompt(self) -> str:
        return get_prompt("review.methodology_agent").text

    def _build_user_prompt(
        self,
        sections: dict[str, str],
        rag_context: str | None,
        hitl_instruction: str | None,
    ) -> str:
        kb_block = f"\n## Knowledge Base Context\n{rag_context}" if rag_context else ""
        hitl_block = (
            f"\n## Human Reviewer Note\n{hitl_instruction}" if hitl_instruction else ""
        )
        return f"""Evaluate the methodology and rigor of this manuscript.
{kb_block}{hitl_block}

## Methodology Section
{sections.get('methodology', 'Not provided')[:6000]}

## Results Section
{sections.get('results', 'Not provided')[:3000]}

Return JSON:
{{
  "summary": "2-3 sentence methodology assessment",
  "score": 7.0,
  "comments": [
    {{
      "type": "major|minor|suggestion|strength",
      "section": "methodology|results|statistics",
      "content": "Comment text...",
      "evidence_quote": "Direct quote if applicable",
      "severity": "critical|high|medium|low|info"
    }}
  ]
}}"""

    def _parse_response(self, raw: dict[str, Any]) -> AgentResult:
        return AgentResult(
            agent_name=self.name,
            agent_role=self.role,
            summary=raw.get("summary", ""),
            score=raw.get("score"),
            score_label="Methodology Score",
            comments=_parse_comment_list(
                raw.get("comments", []), "methodology", "major"
            ),
            raw_output=raw,
        )


# ---------------------------------------------------------------------------
# 3. Writing Quality Agent
# ---------------------------------------------------------------------------


class WritingAgent(BaseReviewAgent):
    """Evaluates clarity, language quality, structure, and academic style."""

    @property
    def name(self) -> str:
        return "writing_agent"

    @property
    def role(self) -> str:
        return "Writing Quality Reviewer"

    @property
    def system_prompt(self) -> str:
        return get_prompt("review.writing_agent").text

    def _build_user_prompt(
        self,
        sections: dict[str, str],
        rag_context: str | None,
        hitl_instruction: str | None,
    ) -> str:
        hitl_block = (
            f"\n## Human Reviewer Note\n{hitl_instruction}" if hitl_instruction else ""
        )
        return f"""Evaluate the writing quality of this manuscript.
{hitl_block}

## Abstract
{sections.get('abstract', 'Not provided')[:2000]}

## Introduction
{sections.get('introduction', 'Not provided')[:3000]}

## Discussion
{sections.get('discussion', 'Not provided')[:3000]}

## Conclusion
{sections.get('conclusion', 'Not provided')[:2000]}

Return JSON:
{{
  "summary": "2-3 sentence writing quality assessment",
  "score": 7.0,
  "comments": [
    {{
      "type": "major|minor|suggestion|strength",
      "section": "abstract|introduction|discussion|conclusion|general",
      "content": "Comment text...",
      "evidence_quote": "Problematic sentence if applicable",
      "severity": "critical|high|medium|low|info"
    }}
  ]
}}"""

    def _parse_response(self, raw: dict[str, Any]) -> AgentResult:
        return AgentResult(
            agent_name=self.name,
            agent_role=self.role,
            summary=raw.get("summary", ""),
            score=raw.get("score"),
            score_label="Writing Quality Score",
            comments=_parse_comment_list(raw.get("comments", []), "writing", "minor"),
            raw_output=raw,
        )


# ---------------------------------------------------------------------------
# 4. Compliance Agent
# ---------------------------------------------------------------------------


class ComplianceAgent(BaseReviewAgent):
    """Checks ethics, data availability, conflict of interest, and reporting standards."""

    @property
    def name(self) -> str:
        return "compliance_agent"

    @property
    def role(self) -> str:
        return "Ethics & Compliance Reviewer"

    @property
    def system_prompt(self) -> str:
        return get_prompt("review.compliance_agent").text

    def _build_user_prompt(
        self,
        sections: dict[str, str],
        rag_context: str | None,
        hitl_instruction: str | None,
    ) -> str:
        hitl_block = (
            f"\n## Human Reviewer Note\n{hitl_instruction}" if hitl_instruction else ""
        )
        return f"""Check compliance and ethics of this manuscript.
{hitl_block}

## Full Text (excerpt)
{sections.get('full_text', '')[:8000]}

Return JSON:
{{
  "summary": "Compliance assessment summary",
  "score": 8.0,
  "checklist": {{
    "ethics_approval": true,
    "informed_consent": true,
    "data_availability": false,
    "conflict_of_interest": true,
    "funding_disclosure": true,
    "author_contributions": false,
    "registration": null
  }},
  "comments": [
    {{
      "type": "major|minor|suggestion",
      "section": "ethics|data|disclosure|general",
      "content": "Missing or incomplete item...",
      "evidence_quote": null,
      "severity": "critical|high|medium|low|info"
    }}
  ]
}}"""

    def _parse_response(self, raw: dict[str, Any]) -> AgentResult:
        result = AgentResult(
            agent_name=self.name,
            agent_role=self.role,
            summary=raw.get("summary", ""),
            score=raw.get("score"),
            score_label="Compliance Score",
            comments=_parse_comment_list(
                raw.get("comments", []), "compliance", "major"
            ),
            raw_output=raw,
        )
        return result


# ---------------------------------------------------------------------------
# 5. Domain Expert Agent
# ---------------------------------------------------------------------------


class DomainExpertAgent(BaseReviewAgent):
    """
    Applies domain-specific evaluation criteria from the DomainFramework + KB.
    Criteria are injected via rag_context at runtime.
    """

    @property
    def name(self) -> str:
        return "domain_expert_agent"

    @property
    def role(self) -> str:
        return "Domain Expert Reviewer"

    @property
    def system_prompt(self) -> str:
        return get_prompt("review.domain_expert_agent").text

    def _build_user_prompt(
        self,
        sections: dict[str, str],
        rag_context: str | None,
        hitl_instruction: str | None,
    ) -> str:
        kb_block = (
            f"\n## Domain Framework & Knowledge Base\n{rag_context}"
            if rag_context
            else "\n## Note\nNo domain framework provided — apply general field standards."
        )
        hitl_block = (
            f"\n## Human Reviewer Note\n{hitl_instruction}" if hitl_instruction else ""
        )
        return f"""Apply domain-specific criteria to evaluate this manuscript.
{kb_block}{hitl_block}

## Title
{sections.get('title', 'Unknown')}

## Methodology
{sections.get('methodology', 'Not provided')[:4000]}

## Results
{sections.get('results', 'Not provided')[:4000]}

## Discussion
{sections.get('discussion', 'Not provided')[:3000]}

Return JSON:
{{
  "summary": "Domain expert assessment summary",
  "score": 7.0,
  "comments": [
    {{
      "type": "major|minor|suggestion|strength",
      "section": "methodology|results|discussion|domain_specific",
      "content": "Domain-specific comment...",
      "evidence_quote": "Quote from manuscript if applicable",
      "severity": "critical|high|medium|low|info"
    }}
  ]
}}"""

    def _parse_response(self, raw: dict[str, Any]) -> AgentResult:
        return AgentResult(
            agent_name=self.name,
            agent_role=self.role,
            summary=raw.get("summary", ""),
            score=raw.get("score"),
            score_label="Domain Expert Score",
            comments=_parse_comment_list(raw.get("comments", []), "domain", "major"),
            raw_output=raw,
        )


# ---------------------------------------------------------------------------
# 6. Meta-Reviewer Agent
# ---------------------------------------------------------------------------


class MetaReviewerAgent(BaseReviewAgent):
    """
    Synthesizes outputs from all other agents into a final editorial decision.
    Takes a summary of agent outputs as rag_context instead of KB passages.
    """

    @property
    def name(self) -> str:
        return "meta_reviewer_agent"

    @property
    def role(self) -> str:
        return "Meta-Reviewer (Editorial Decision)"

    @property
    def system_prompt(self) -> str:
        return get_prompt("review.meta_reviewer_agent").text

    def _build_user_prompt(
        self,
        sections: dict[str, str],
        rag_context: str | None,
        hitl_instruction: str | None,
    ) -> str:
        # For meta-reviewer, rag_context contains the agent summaries
        agent_summaries = rag_context or "No agent summaries available."
        hitl_block = (
            f"\n## Human Editor Note\n{hitl_instruction}" if hitl_instruction else ""
        )
        return f"""Synthesize the following reviewer assessments and make the final editorial decision.
{hitl_block}

## Individual Reviewer Assessments
{agent_summaries}

## Manuscript Title
{sections.get('title', 'Unknown')}

## Abstract
{sections.get('abstract', 'Not provided')[:1500]}

Return JSON:
{{
  "summary": "Overall editorial assessment (3-4 sentences)",
  "recommendation": "accept|minor_revision|major_revision|reject",
  "recommendation_justification": "Detailed justification for the decision...",
  "required_revisions": [
    "Priority 1: ...",
    "Priority 2: ..."
  ],
  "strengths": ["Strength 1...", "Strength 2..."],
  "major_concerns": ["Concern 1...", "Concern 2..."],
  "scores": {{
    "scope": 7.5,
    "methodology": 7.0,
    "writing": 6.5,
    "compliance": 8.0,
    "domain_expertise": 7.0,
    "overall": 7.2
  }},
  "comments": []
}}"""

    def _parse_response(self, raw: dict[str, Any]) -> AgentResult:
        # Embed key fields as structured comments for storage
        comments = []
        for rev in raw.get("required_revisions", []):
            comments.append(
                ReviewComment(
                    comment_type="major",
                    section="final_decision",
                    content=rev,
                    severity="high",
                )
            )
        for concern in raw.get("major_concerns", []):
            comments.append(
                ReviewComment(
                    comment_type="major",
                    section="final_decision",
                    content=concern,
                    severity="high",
                )
            )
        for strength in raw.get("strengths", []):
            comments.append(
                ReviewComment(
                    comment_type="strength",
                    section="final_decision",
                    content=strength,
                    severity="info",
                )
            )

        return AgentResult(
            agent_name=self.name,
            agent_role=self.role,
            summary=raw.get("summary", ""),
            score=raw.get("scores", {}).get("overall"),
            score_label="Overall Score",
            comments=comments,
            raw_output=raw,
        )
