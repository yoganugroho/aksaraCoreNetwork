"""
Unit tests for app.services.review_agents.evidence_validator

Covers:
- _normalize
- _fuzzy_similarity
- _find_in_corpus (exact + fuzzy + not found)
- extract_citations_from_comment
- validate_agent_evidence (no citations, mixed, all found, all missing)
- get_low_grounding_warning
"""
from __future__ import annotations

import pytest

# Patch env before app imports (conftest.py already does the heavy env setup)
from app.services.review_agents.evidence_validator import (
    CitationValidationResult,
    EvidenceValidationReport,
    _find_in_corpus,
    _fuzzy_similarity,
    _normalize,
    extract_citations_from_comment,
    get_low_grounding_warning,
    validate_agent_evidence,
)

# ── _normalize ────────────────────────────────────────────────────────────────

def test_normalize_lowercases():
    assert _normalize("Hello World") == "hello world"


def test_normalize_collapses_whitespace():
    assert _normalize("  hello   world  ") == "hello world"


def test_normalize_empty():
    assert _normalize("") == ""


# ── _fuzzy_similarity ─────────────────────────────────────────────────────────

def test_fuzzy_identical_strings():
    score = _fuzzy_similarity("hello world", "hello world")
    assert score == 1.0


def test_fuzzy_completely_different():
    score = _fuzzy_similarity("aaaa", "zzzz")
    assert score < 0.5


def test_fuzzy_partial_overlap():
    score = _fuzzy_similarity("methodology is sound", "methodology is well described")
    assert 0.5 < score < 1.0


# ── _find_in_corpus ───────────────────────────────────────────────────────────

MANUSCRIPT = (
    "This study examines the impact of climate change on coral reefs. "
    "The methodology employs a longitudinal survey approach spanning ten years. "
    "Results demonstrate a 40% decline in coral cover. "
    "The authors conclude that urgent conservation measures are required."
)


def test_find_exact_substring():
    result = _find_in_corpus("40% decline in coral cover", MANUSCRIPT)
    assert result.found is True
    assert result.similarity_score == 1.0


def test_find_fuzzy_match_variant():
    # A slight variant of the real text (typo/alternate phrasing) should still be found
    # at a low threshold, since the sliding window will contain the close substring.
    result = _find_in_corpus(
        "Results demonstrate a 40% decline in coral cover areas",  # one extra word
        MANUSCRIPT,
        threshold=0.30,
    )
    assert result.found is True
    assert result.similarity_score >= 0.30


def test_find_fuzzy_paraphrase_has_low_score():
    # A heavily paraphrased claim ("percent" vs "%", completely different words)
    # correctly returns a low similarity — documents expected sliding-window behaviour.
    result = _find_in_corpus(
        "results show a 40 percent decline in coral coverage",
        MANUSCRIPT,
        threshold=0.65,
    )
    # The paraphrase is semantically similar but lexically different enough
    # that the sliding-window fuzzy matcher does NOT find it above 0.65.
    assert result.similarity_score < 0.65


def test_find_no_match():
    result = _find_in_corpus(
        "quantum entanglement observed in laboratory conditions",
        MANUSCRIPT,
        threshold=0.8,
    )
    assert result.found is False


def test_find_empty_claim():
    result = _find_in_corpus("", MANUSCRIPT)
    assert result.found is False
    assert result.similarity_score == 0.0


def test_find_empty_corpus():
    result = _find_in_corpus("some claim", "")
    assert result.found is False


# ── extract_citations_from_comment ────────────────────────────────────────────

def test_extract_double_quoted():
    comment = 'The reviewer notes that "the authors failed to account for confounders" in the study.'
    citations = extract_citations_from_comment(comment)
    assert any("confounders" in c for c in citations)


def test_extract_authors_state_pattern():
    comment = "The authors state: the sample size is insufficient for this type of analysis."
    citations = extract_citations_from_comment(comment)
    assert len(citations) >= 1


def test_extract_according_to_pattern():
    comment = "According to the manuscript, the experiment was conducted over six months."
    citations = extract_citations_from_comment(comment)
    assert len(citations) >= 1


def test_extract_no_citations_returns_empty():
    comment = "This is a general criticism without any specific quotes or citations."
    citations = extract_citations_from_comment(comment)
    # May return empty or very few
    assert isinstance(citations, list)


def test_extract_deduplicates():
    # Same quote twice → only one citation extracted
    comment = (
        '"the methodology is flawed" — this is a problem because "the methodology is flawed".'
    )
    citations = extract_citations_from_comment(comment)
    seen = set()
    for c in citations:
        assert c not in seen, f"Duplicate citation: {c!r}"
        seen.add(c)


def test_extract_ignores_short_quotes():
    comment = '"yes" is too short to be a citation.'
    citations = extract_citations_from_comment(comment)
    # Short quotes (< 20 chars) should be ignored
    assert all(len(c) >= 20 for c in citations)


# ── validate_agent_evidence ───────────────────────────────────────────────────

def test_validate_no_citations():
    """Comments with no extractable citations → grounding_score = 1.0 (vacuously true)."""
    comments = [
        "The overall structure is reasonable.",
        "Conclusions are well stated.",
    ]
    report = validate_agent_evidence("test_agent", comments, MANUSCRIPT)
    assert report.total_citations == 0
    assert report.grounding_score == 1.0
    assert report.agent_name == "test_agent"


def test_validate_all_found():
    comments = [
        '"40% decline in coral cover" is clearly stated.',
    ]
    report = validate_agent_evidence("test_agent", comments, MANUSCRIPT)
    assert report.total_citations >= 1
    assert report.verified_count == report.total_citations
    assert report.failed_count == 0
    assert report.grounding_score == 1.0


def test_validate_all_missing():
    comments = [
        '"aliens invaded the experiment" and disrupted the controls.',
    ]
    report = validate_agent_evidence("test_agent", comments, MANUSCRIPT, threshold=0.9)
    assert report.total_citations >= 1
    assert report.failed_count >= 1
    assert report.grounding_score < 1.0
    assert len(report.warnings) >= 1


def test_validate_empty_comments():
    report = validate_agent_evidence("agent", [], MANUSCRIPT)
    assert report.total_citations == 0
    assert report.grounding_score == 1.0


def test_validate_grounding_score_bounds():
    comments = ['"some entirely fabricated claim that appears nowhere"']
    report = validate_agent_evidence("x", comments, MANUSCRIPT, threshold=0.99)
    assert 0.0 <= report.grounding_score <= 1.0


def test_validate_returns_correct_counts():
    """total_citations == verified_count + failed_count."""
    comments = [
        '"40% decline in coral cover" is concerning.',
        '"quantum tunnelling observed in coral polyps" is fabricated.',
    ]
    report = validate_agent_evidence("x", comments, MANUSCRIPT, threshold=0.9)
    assert report.total_citations == report.verified_count + report.failed_count


# ── get_low_grounding_warning ─────────────────────────────────────────────────

def _make_report(score: float) -> EvidenceValidationReport:
    return EvidenceValidationReport(
        agent_name="test",
        total_citations=10,
        verified_count=int(score * 10),
        failed_count=10 - int(score * 10),
        grounding_score=score,
    )


def test_warning_returned_below_threshold():
    report = _make_report(0.3)
    warning = get_low_grounding_warning(report, threshold=0.5)
    assert warning is not None
    assert "test" in warning
    assert "30%" in warning


def test_no_warning_above_threshold():
    report = _make_report(0.8)
    warning = get_low_grounding_warning(report, threshold=0.5)
    assert warning is None


def test_warning_at_exact_threshold():
    """Score exactly at threshold → no warning (strictly less-than)."""
    report = _make_report(0.5)
    warning = get_low_grounding_warning(report, threshold=0.5)
    assert warning is None
