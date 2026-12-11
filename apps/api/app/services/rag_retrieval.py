"""
RAG retrieval service — hybrid dense + BM25 + MMR retrieval.

Retrieves relevant passages from the reviewer knowledge base
to inject as context into review agent prompts.
"""

from __future__ import annotations

import logging
import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

TOP_K_DENSE = 20  # candidates from dense retrieval
TOP_K_BM25 = 20  # candidates from BM25 retrieval
FINAL_TOP_K = 6  # final passages after MMR re-ranking
MMR_LAMBDA = 0.6  # diversity vs relevance tradeoff (1.0 = pure relevance)


# ---------------------------------------------------------------------------
# Dense retrieval (cosine similarity over stored embeddings)
# ---------------------------------------------------------------------------


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two vectors."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _dense_retrieve(
    query_embedding: list[float],
    chunks: list,  # list of ReviewerKBChunk ORM objects
    top_k: int = TOP_K_DENSE,
) -> list[tuple[object, float]]:
    """
    Retrieve top-k chunks by cosine similarity to query embedding.
    Returns list of (chunk, score) tuples sorted by score descending.
    """
    scored = []
    for chunk in chunks:
        if chunk.embedding:
            score = _cosine_similarity(query_embedding, chunk.embedding)
            scored.append((chunk, score))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:top_k]


# ---------------------------------------------------------------------------
# BM25 retrieval
# ---------------------------------------------------------------------------


def _bm25_retrieve(
    query: str,
    chunks: list,
    top_k: int = TOP_K_BM25,
) -> list[tuple[object, float]]:
    """
    Retrieve top-k chunks using BM25 lexical scoring.
    """
    from rank_bm25 import BM25Okapi

    if not chunks:
        return []

    tokenized_corpus = [c.content.lower().split() for c in chunks]
    bm25 = BM25Okapi(tokenized_corpus)
    query_tokens = query.lower().split()
    scores = bm25.get_scores(query_tokens)

    scored = [(chunks[i], float(scores[i])) for i in range(len(chunks))]
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:top_k]


# ---------------------------------------------------------------------------
# MMR re-ranking (Maximal Marginal Relevance)
# ---------------------------------------------------------------------------


def _mmr_rerank(
    candidates: list[tuple[object, float]],
    query_embedding: list[float],
    top_k: int = FINAL_TOP_K,
    lambda_param: float = MMR_LAMBDA,
) -> list[tuple[object, float]]:
    """
    MMR re-ranking to balance relevance and diversity.

    For each step, selects the candidate that maximizes:
        lambda * relevance_score - (1 - lambda) * max_similarity_to_selected
    """
    if not candidates:
        return []

    selected: list[tuple[object, float]] = []
    remaining = list(candidates)

    while remaining and len(selected) < top_k:
        best_score = -float("inf")
        best_idx = 0

        for i, (chunk, rel_score) in enumerate(remaining):
            # Diversity penalty: max cosine sim to already-selected chunks
            if not selected:
                diversity_penalty = 0.0
            else:
                chunk_emb = chunk.embedding or []
                sims_to_selected = [
                    _cosine_similarity(chunk_emb, sel_chunk.embedding or [])
                    for sel_chunk, _ in selected
                ]
                diversity_penalty = max(sims_to_selected) if sims_to_selected else 0.0

            mmr_score = (
                lambda_param * rel_score - (1 - lambda_param) * diversity_penalty
            )

            if mmr_score > best_score:
                best_score = mmr_score
                best_idx = i

        selected.append(remaining.pop(best_idx))

    return selected


# ---------------------------------------------------------------------------
# Main retrieval function
# ---------------------------------------------------------------------------


def retrieve_context(
    db: Session,
    owner_id: str,
    query: str,
    manuscript_id: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    top_k: int = FINAL_TOP_K,
    domain_framework_id: str | None = None,
) -> str:
    """
    Retrieve relevant KB passages for a given query.
    Uses hybrid dense+BM25 retrieval with MMR re-ranking.

    Returns:
        Formatted string of retrieved passages for injection into prompts.
    """
    import uuid

    from app.models.reviewer_knowledge_base import ReviewerKB, ReviewerKBChunk

    owner_uuid = uuid.UUID(owner_id)

    # Load all chunks for this user's KB entries
    kb_query = (
        db.query(ReviewerKBChunk)
        .join(ReviewerKB)
        .filter(
            ReviewerKB.owner_id == owner_uuid,
            ReviewerKB.is_active == True,  # noqa: E712
        )
    )

    chunks = kb_query.all()
    if not chunks:
        logger.info(f"[RAG] No KB chunks found for owner {owner_id}")
        return ""

    logger.info(f"[RAG] Searching {len(chunks)} KB chunks for: '{query[:80]}'")

    # BM25 retrieval (always available)
    bm25_results = _bm25_retrieve(query, chunks, top_k=TOP_K_BM25)

    # Dense retrieval (if embedding provider available)
    dense_results: list[tuple[object, float]] = []
    if api_key and provider in ("openai", "openrouter", "google"):
        try:
            from app.services.kb_ingestion import _compute_embedding

            query_embedding = _compute_embedding(
                query, provider, model or "", api_key, base_url
            )
            if query_embedding:
                dense_results = _dense_retrieve(
                    query_embedding, chunks, top_k=TOP_K_DENSE
                )
        except Exception as e:
            logger.warning(f"[RAG] Dense retrieval failed, using BM25 only: {e}")

    # Merge candidates (union of dense + BM25, normalize scores)
    seen_ids: set = set()
    merged: list[tuple[object, float]] = []

    # Normalize BM25 scores to [0, 1]
    max_bm25 = max((s for _, s in bm25_results), default=1.0) or 1.0
    for chunk, score in bm25_results:
        if chunk.id not in seen_ids:
            seen_ids.add(chunk.id)
            merged.append((chunk, score / max_bm25 * 0.5))  # BM25 weight: 50%

    # Dense scores already in [0, 1] (cosine)
    for chunk, score in dense_results:
        if chunk.id not in seen_ids:
            seen_ids.add(chunk.id)
            merged.append((chunk, score * 0.5))  # Dense weight: 50%
        else:
            # Boost score for chunks that appear in both
            for i, (c, s) in enumerate(merged):
                if c.id == chunk.id:
                    merged[i] = (c, s + score * 0.5)
                    break

    merged.sort(key=lambda x: x[1], reverse=True)

    # MMR re-ranking for diversity
    if dense_results:
        # Use query embedding for MMR if available
        try:
            from app.services.kb_ingestion import _compute_embedding

            query_emb = _compute_embedding(
                query, provider, model or "", api_key, base_url
            )  # type: ignore
            final_results = _mmr_rerank(merged[:TOP_K_DENSE], query_emb, top_k=top_k)
        except Exception:
            final_results = merged[:top_k]
    else:
        final_results = merged[:top_k]

    # Format results as readable context block
    if not final_results:
        return ""

    passages = []
    for i, (chunk, score) in enumerate(final_results, 1):
        kb_name = (
            chunk.kb.name if hasattr(chunk, "kb") and chunk.kb else "Knowledge Base"
        )
        passages.append(
            f"[Passage {i} | Source: {kb_name} | Relevance: {score:.2f}]\n{chunk.content}"
        )

    context = "\n\n---\n\n".join(passages)
    logger.info(f"[RAG] Retrieved {len(final_results)} passages ({len(context)} chars)")
    return context


def format_agent_summaries_for_meta(agent_results: list) -> str:
    """
    Format a list of AgentResult objects into a readable summary
    for the MetaReviewerAgent's context.
    """
    summaries = []
    for result in agent_results:
        major_comments = [
            c.content for c in result.comments if c.comment_type == "major"
        ]
        score_str = (
            f" | Score: {result.score:.1f}/10" if result.score is not None else ""
        )
        summary_block = (
            f"### {result.agent_role}{score_str}\n" f"**Summary:** {result.summary}\n"
        )
        if major_comments:
            summary_block += "**Major Concerns:**\n"
            for i, c in enumerate(major_comments[:5], 1):
                summary_block += f"  {i}. {c}\n"
        if result.error:
            summary_block += f"**Error:** {result.error}\n"
        summaries.append(summary_block)

    return "\n\n".join(summaries)
