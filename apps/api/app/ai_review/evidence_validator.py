"""
Evidence validator for review agent outputs.

Validates that citations and evidence claims in AI-generated review comments
actually trace back to text present in the source manuscript, preventing
hallucinated or fabricated citations.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher


@dataclass
class CitationValidationResult:
    """Result of validating a single citation."""

    citation_text: str
    found: bool
    similarity_score: float
    closest_match: str | None = None
    page_hint: str | None = None


@dataclass
class EvidenceValidationReport:
    """Full validation report for one agent's output."""

    agent_name: str
    total_citations: int
    verified_count: int
    failed_count: int
    grounding_score: float  # 0.0–1.0
    results: list[CitationValidationResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _normalize(text: str) -> str:
    """Lowercase + collapse whitespace for fuzzy matching."""
    return re.sub(r"\s+", " ", text.lower().strip())


def _fuzzy_similarity(a: str, b: str) -> float:
    """Sequence-matcher similarity ratio."""
    return SequenceMatcher(None, a, b).ratio()


def _find_in_corpus(
    claim: str,
    full_text: str,
    window: int = 300,
    threshold: float = 0.65,
) -> CitationValidationResult:
    """
    Slide a window over full_text and find the best matching passage
    for a given claim string.

    Args:
        claim: Short claim or quote to locate.
        full_text: Full manuscript text to search.
        window: Character window size to compare against.
        threshold: Minimum similarity to consider "found".

    Returns:
        CitationValidationResult
    """
    norm_claim = _normalize(claim[:400])  # Only first 400 chars of claim
    norm_text = _normalize(full_text)

    if not norm_claim or not norm_text:
        return CitationValidationResult(
            citation_text=claim,
            found=False,
            similarity_score=0.0,
        )

    # Exact substring check first (fast path)
    if norm_claim in norm_text:
        return CitationValidationResult(
            citation_text=claim,
            found=True,
            similarity_score=1.0,
            closest_match=claim[:200],
        )

    # Sliding window fuzzy search
    best_score = 0.0
    best_window = ""
    step = window // 2  # 50% overlap
    for i in range(0, max(1, len(norm_text) - window), step):
        chunk = norm_text[i : i + window]
        score = _fuzzy_similarity(norm_claim, chunk)
        if score > best_score:
            best_score = score
            best_window = chunk

    found = best_score >= threshold
    return CitationValidationResult(
        citation_text=claim,
        found=found,
        similarity_score=round(best_score, 3),
        closest_match=best_window[:200] if found else None,
    )


def extract_citations_from_comment(comment: str) -> list[str]:
    """
    Heuristically extract quoted or referenced claims from a review comment.

    Looks for:
    - Quoted text in "double quotes" or 'single quotes'
    - Text prefixed by "the authors state", "the paper claims", etc.
    - Text in parenthetical citations like (p. 3) or (Section 2)
    """
    citations = []

    # Quoted passages
    citations.extend(re.findall(r'"([^"]{20,300})"', comment))
    citations.extend(re.findall(r"'([^']{20,300})'", comment))

    # "The authors state/claim/write..." patterns
    claim_patterns = [
        r"(?:authors?\s+(?:state|claim|report|show|demonstrate|write|note|argue|assert)s?)[:\s]+(.{20,300}?)(?:\.|$)",
        r"(?:paper|manuscript|study)\s+(?:states?|claims?|reports?|shows?)[:\s]+(.{20,300}?)(?:\.|$)",
        r"(?:according\s+to\s+the\s+(?:paper|manuscript|authors?)),?\s+(.{20,300}?)(?:\.|$)",
    ]
    for pat in claim_patterns:
        for match in re.finditer(pat, comment, re.IGNORECASE):
            citations.append(match.group(1).strip())

    # Deduplicate while preserving order
    seen: set[str] = set()
    unique = []
    for c in citations:
        key = _normalize(c[:100])
        if key not in seen and len(key) > 10:
            seen.add(key)
            unique.append(c)

    return unique


def validate_agent_evidence(
    agent_name: str,
    comments: list[str],
    full_manuscript_text: str,
    threshold: float = 0.65,
) -> EvidenceValidationReport:
    """
    Validate all citations across a list of review comments for one agent.

    Args:
        agent_name: Name of the review agent (for reporting).
        comments: List of comment strings from the agent.
        full_manuscript_text: Full text of the manuscript (for grounding).
        threshold: Similarity threshold to consider a citation verified.

    Returns:
        EvidenceValidationReport
    """
    all_results: list[CitationValidationResult] = []
    warnings: list[str] = []

    for i, comment in enumerate(comments):
        if not comment:
            continue
        citations = extract_citations_from_comment(comment)

        if not citations:
            # Comment makes no citable claims; skip grounding check
            continue

        for citation in citations:
            result = _find_in_corpus(
                citation, full_manuscript_text, threshold=threshold
            )
            all_results.append(result)

            if not result.found:
                warnings.append(
                    f"Comment #{i + 1}: Unverified citation "
                    f"(score={result.similarity_score:.2f}): "
                    f'"{citation[:80]}..."'
                )

    total = len(all_results)
    verified = sum(1 for r in all_results if r.found)
    grounding_score = (
        (verified / total) if total > 0 else 1.0
    )  # No citations = no hallucinations

    return EvidenceValidationReport(
        agent_name=agent_name,
        total_citations=total,
        verified_count=verified,
        failed_count=total - verified,
        grounding_score=round(grounding_score, 3),
        results=all_results,
        warnings=warnings,
    )


def get_low_grounding_warning(
    report: EvidenceValidationReport, threshold: float = 0.5
) -> str | None:
    """
    Return a warning string if the agent's grounding score is below threshold.
    Returns None if grounding is acceptable.
    """
    if report.grounding_score < threshold:
        return (
            f"Agent '{report.agent_name}' has low evidence grounding "
            f"({report.grounding_score:.0%} verified, "
            f"{report.failed_count}/{report.total_citations} unverified citations). "
            "Review output carefully."
        )
    return None
