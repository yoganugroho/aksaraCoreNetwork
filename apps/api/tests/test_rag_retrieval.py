"""
Unit tests for app.services.rag_retrieval (pure-Python functions only)

Tests _cosine_similarity, _dense_retrieve, _bm25_retrieve, _mmr_rerank,
and format_agent_summaries_for_meta without requiring a database.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.services.rag_retrieval import (
    FINAL_TOP_K,
    MMR_LAMBDA,
    TOP_K_BM25,
    TOP_K_DENSE,
    _bm25_retrieve,
    _cosine_similarity,
    _dense_retrieve,
    _mmr_rerank,
    format_agent_summaries_for_meta,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_chunk(content: str, embedding: list[float] | None = None, chunk_id: int = 1):
    """Build a fake ReviewerKBChunk-like object."""
    chunk = SimpleNamespace()
    chunk.id = chunk_id
    chunk.content = content
    chunk.embedding = embedding
    chunk.kb = SimpleNamespace(name="TestKB")
    return chunk


# ── _cosine_similarity ────────────────────────────────────────────────────────

def test_cosine_identical_vectors():
    v = [1.0, 0.0, 0.0]
    assert _cosine_similarity(v, v) == pytest.approx(1.0)


def test_cosine_orthogonal_vectors():
    a = [1.0, 0.0, 0.0]
    b = [0.0, 1.0, 0.0]
    assert _cosine_similarity(a, b) == pytest.approx(0.0)


def test_cosine_opposite_vectors():
    a = [1.0, 0.0]
    b = [-1.0, 0.0]
    assert _cosine_similarity(a, b) == pytest.approx(-1.0)


def test_cosine_empty_vectors():
    assert _cosine_similarity([], []) == 0.0


def test_cosine_mismatched_lengths():
    assert _cosine_similarity([1.0, 2.0], [1.0]) == 0.0


def test_cosine_zero_vector():
    assert _cosine_similarity([0.0, 0.0], [1.0, 1.0]) == 0.0


def test_cosine_real_values():
    a = [0.6, 0.8]
    b = [0.8, 0.6]
    score = _cosine_similarity(a, b)
    assert 0.9 < score < 1.0  # similar but not identical


# ── _dense_retrieve ───────────────────────────────────────────────────────────

def test_dense_retrieve_sorts_by_similarity():
    chunks = [
        _make_chunk("doc1", [1.0, 0.0], chunk_id=1),
        _make_chunk("doc2", [0.0, 1.0], chunk_id=2),
        _make_chunk("doc3", [0.9, 0.1], chunk_id=3),
    ]
    query_emb = [1.0, 0.0]
    results = _dense_retrieve(query_emb, chunks, top_k=3)
    scores = [s for _, s in results]
    assert scores == sorted(scores, reverse=True)


def test_dense_retrieve_respects_top_k():
    chunks = [_make_chunk(f"doc{i}", [float(i), 0.0], chunk_id=i) for i in range(1, 11)]
    results = _dense_retrieve([1.0, 0.0], chunks, top_k=3)
    assert len(results) == 3


def test_dense_retrieve_skips_chunks_without_embedding():
    chunks = [
        _make_chunk("has embedding", [1.0, 0.0], chunk_id=1),
        _make_chunk("no embedding", None, chunk_id=2),
    ]
    results = _dense_retrieve([1.0, 0.0], chunks, top_k=5)
    assert all(chunk.embedding is not None for chunk, _ in results)


def test_dense_retrieve_empty_chunks():
    results = _dense_retrieve([1.0, 0.0], [], top_k=5)
    assert results == []


# ── _bm25_retrieve ────────────────────────────────────────────────────────────

def test_bm25_retrieve_returns_results():
    chunks = [
        _make_chunk("the methodology is a longitudinal survey", chunk_id=1),
        _make_chunk("results show statistical significance", chunk_id=2),
        _make_chunk("quantum entanglement in biology is impossible", chunk_id=3),
    ]
    results = _bm25_retrieve("methodology survey", chunks, top_k=2)
    assert len(results) == 2
    # The methodology chunk should rank higher
    top_chunk, _ = results[0]
    assert "methodology" in top_chunk.content


def test_bm25_retrieve_respects_top_k():
    chunks = [_make_chunk(f"document {i}", chunk_id=i) for i in range(10)]
    results = _bm25_retrieve("document", chunks, top_k=4)
    assert len(results) == 4


def test_bm25_retrieve_empty_chunks():
    results = _bm25_retrieve("anything", [], top_k=5)
    assert results == []


def test_bm25_retrieve_returns_scores():
    chunks = [
        _make_chunk("coral reef ecology study", chunk_id=1),
        _make_chunk("machine learning optimization", chunk_id=2),
    ]
    results = _bm25_retrieve("coral reef", chunks, top_k=2)
    assert all(isinstance(score, float) for _, score in results)


# ── _mmr_rerank ───────────────────────────────────────────────────────────────

def test_mmr_rerank_reduces_diversity():
    """MMR should not pick two nearly identical chunks."""
    emb_a = [1.0, 0.0, 0.0]
    emb_b = [0.99, 0.01, 0.0]   # very similar to a
    emb_c = [0.0, 0.0, 1.0]     # diverse

    chunks = [
        _make_chunk("similar 1", emb_a, chunk_id=1),
        _make_chunk("similar 2", emb_b, chunk_id=2),
        _make_chunk("diverse", emb_c, chunk_id=3),
    ]
    candidates = [(c, 0.9) for c in chunks]
    results = _mmr_rerank(candidates, emb_a, top_k=2)
    assert len(results) == 2
    result_ids = {c.id for c, _ in results}
    # chunk 3 (diverse) should be preferred over chunk 2 (near-duplicate)
    assert 3 in result_ids


def test_mmr_rerank_empty_candidates():
    results = _mmr_rerank([], [1.0, 0.0], top_k=5)
    assert results == []


def test_mmr_rerank_fewer_candidates_than_top_k():
    chunk = _make_chunk("only one", [1.0, 0.0], chunk_id=1)
    results = _mmr_rerank([(chunk, 0.9)], [1.0, 0.0], top_k=5)
    assert len(results) == 1


def test_mmr_rerank_respects_top_k():
    chunks = [
        _make_chunk(f"doc{i}", [float(i) / 10, 0.0], chunk_id=i)
        for i in range(1, 8)
    ]
    candidates = [(c, 0.9 - i * 0.05) for i, c in enumerate(chunks)]
    results = _mmr_rerank(candidates, [1.0, 0.0], top_k=3)
    assert len(results) == 3


# ── format_agent_summaries_for_meta ──────────────────────────────────────────

def _make_agent_result(name, role, summary, score=None, comments=(), error=None):
    """Build a fake AgentResult-like object."""
    result = SimpleNamespace()
    result.agent_name = name
    result.agent_role = role
    result.summary = summary
    result.score = score
    result.error = error
    result.comments = []
    for ctype, content in comments:
        c = SimpleNamespace()
        c.comment_type = ctype
        c.content = content
        result.comments.append(c)
    return result


def test_format_includes_agent_role():
    results = [_make_agent_result("scope", "Scope Reviewer", "Good scope.")]
    output = format_agent_summaries_for_meta(results)
    assert "Scope Reviewer" in output


def test_format_includes_summary():
    results = [_make_agent_result("scope", "Scope Reviewer", "Excellent scope coverage.")]
    output = format_agent_summaries_for_meta(results)
    assert "Excellent scope coverage." in output


def test_format_includes_score_when_provided():
    results = [_make_agent_result("meth", "Methodology", "Strong methods.", score=7.5)]
    output = format_agent_summaries_for_meta(results)
    assert "7.5" in output


def test_format_excludes_score_when_none():
    results = [_make_agent_result("meth", "Methodology", "Strong methods.", score=None)]
    output = format_agent_summaries_for_meta(results)
    assert "Score:" not in output


def test_format_includes_major_comments():
    results = [
        _make_agent_result(
            "scope", "Scope Reviewer", "Summary",
            comments=[("major", "The scope is too broad."), ("minor", "Small typo.")],
        )
    ]
    output = format_agent_summaries_for_meta(results)
    assert "The scope is too broad." in output
    # minor comments should NOT be in meta summary
    assert "Small typo." not in output


def test_format_caps_major_comments_at_five():
    comments = [("major", f"Issue {i}") for i in range(10)]
    results = [_make_agent_result("x", "Agent X", "Summary", comments=comments)]
    output = format_agent_summaries_for_meta(results)
    # Only first 5 major comments should appear
    assert "Issue 0" in output
    assert "Issue 4" in output
    assert "Issue 5" not in output


def test_format_includes_error():
    results = [_make_agent_result("x", "Agent X", "Failed.", error="Timeout error")]
    output = format_agent_summaries_for_meta(results)
    assert "Timeout error" in output


def test_format_empty_results():
    output = format_agent_summaries_for_meta([])
    assert output == ""


def test_format_multiple_agents_separated():
    results = [
        _make_agent_result("a", "Agent A", "Summary A."),
        _make_agent_result("b", "Agent B", "Summary B."),
    ]
    output = format_agent_summaries_for_meta(results)
    assert "Agent A" in output
    assert "Agent B" in output
    assert "Summary A." in output
    assert "Summary B." in output
