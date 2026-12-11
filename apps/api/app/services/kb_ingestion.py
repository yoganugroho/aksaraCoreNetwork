"""
Knowledge base ingestion service.

Processes uploaded documents (PDF, DOCX, TXT) into chunks,
computes embeddings, and stores them in reviewer_kb_chunks.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# Chunk configuration
CHUNK_SIZE = 500  # characters per chunk
CHUNK_OVERLAP = 100  # character overlap between chunks


# ---------------------------------------------------------------------------
# Text extraction
# ---------------------------------------------------------------------------


def _extract_text_from_bytes(file_bytes: bytes, filename: str) -> str:
    """Extract plain text from PDF, DOCX, or TXT bytes."""
    name_lower = filename.lower()

    if name_lower.endswith(".pdf"):
        import fitz

        doc = fitz.open(stream=file_bytes, filetype="pdf")
        text = "\n".join(page.get_text() for page in doc)
        doc.close()
        return text

    elif name_lower.endswith(".docx"):
        import io

        from docx import Document

        doc = Document(io.BytesIO(file_bytes))
        return "\n".join(p.text for p in doc.paragraphs)

    elif name_lower.endswith((".txt", ".md")):
        return file_bytes.decode("utf-8", errors="replace")

    else:
        # Fallback: try UTF-8 decode
        return file_bytes.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------


def _chunk_text(
    text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP
) -> list[str]:
    """
    Split text into overlapping character chunks.
    Tries to break at sentence boundaries when possible.
    """
    if not text:
        return []

    chunks = []
    start = 0
    text_len = len(text)

    while start < text_len:
        end = min(start + chunk_size, text_len)

        # Try to break at sentence boundary (. ! ?)
        if end < text_len:
            for boundary_char in (".\n", "!\n", "?\n", ". ", "! ", "? ", "\n\n"):
                boundary = text.rfind(boundary_char, start + overlap, end)
                if boundary != -1:
                    end = boundary + len(boundary_char)
                    break

        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= text_len:
            break
        # Step back by overlap, but always make forward progress
        start = max(end - overlap, start + 1)

    return chunks


# ---------------------------------------------------------------------------
# Embedding
# ---------------------------------------------------------------------------


def _compute_embedding(
    text: str, provider: str, model: str, api_key: str, base_url: str | None = None
) -> list[float]:
    """
    Embed text through the gateway (SPEC-ai-gateway R8) with the caller's
    key. Returns [] when there is no key or the provider has no embeddings,
    so retrieval falls back to BM25 only, as before. The caller sets the
    gateway context; the call is recorded as KB_EMBEDDING.
    """
    from app.ai_gateway import gateway
    from app.ai_gateway.gateway import EmbeddingRequest
    from app.models.ai_run import KeySource

    if not api_key:
        return []
    # On a journal's manuscript the gateway takes the journal's key itself.
    journal = gateway.current().journal_id is not None
    with gateway.assistant("KB_EMBEDDING"):
        vector = gateway.run(
            EmbeddingRequest(text),
            key=None
            if journal
            else gateway.Key(provider, model, api_key, base_url, KeySource.USER),
        )
    if not vector:
        logger.warning(
            f"Provider '{provider}' doesn't support embeddings — using BM25 only"
        )
    return vector


# ---------------------------------------------------------------------------
# Main ingestion function
# ---------------------------------------------------------------------------


def ingest_document(
    db: Session,
    kb_id: str,
    file_bytes: bytes,
    filename: str,
    provider: str,
    model: str,
    api_key: str,
    base_url: str | None = None,
) -> int:
    """
    Ingest a document into the knowledge base.

    Steps:
    1. Extract text
    2. Chunk text
    3. Compute embeddings (if provider supports it)
    4. Store chunks in reviewer_kb_chunks

    Returns:
        Number of chunks stored.
    """
    from app.models.reviewer_knowledge_base import ReviewerKBChunk

    kb_uuid = uuid.UUID(kb_id)

    # Step 1: Extract text
    logger.info(f"[KB:{kb_id}] Extracting text from '{filename}'")
    text = _extract_text_from_bytes(file_bytes, filename)
    if not text.strip():
        raise ValueError(f"Could not extract any text from '{filename}'")

    # Step 2: Chunk
    chunks = _chunk_text(text)
    logger.info(f"[KB:{kb_id}] Split into {len(chunks)} chunks")

    # Step 3: Delete existing chunks for this KB (re-ingestion)
    db.query(ReviewerKBChunk).filter(ReviewerKBChunk.file_id == kb_uuid).delete()

    # Step 4: Embed and store
    stored = 0
    for i, chunk_text in enumerate(chunks):
        content_hash = hashlib.sha256(chunk_text.encode()).hexdigest()

        # Compute embedding (may be empty if provider doesn't support it)
        try:
            embedding = _compute_embedding(
                chunk_text, provider, model, api_key, base_url
            )
        except Exception as e:
            logger.warning(f"[KB:{kb_id}] Embedding failed for chunk {i}: {e}")
            embedding = []

        chunk = ReviewerKBChunk(
            file_id=kb_uuid,  # original FK column
            kb_id=kb_uuid,  # new alias column
            chunk_index=i,
            text=chunk_text,  # original column
            content=chunk_text,  # new column
            content_hash=content_hash,
            embedding=embedding if embedding else None,
            token_count=len(chunk_text.split()),
        )
        db.add(chunk)
        stored += 1

    db.commit()
    logger.info(f"[KB:{kb_id}] Ingested {stored} chunks from '{filename}'")
    return stored
