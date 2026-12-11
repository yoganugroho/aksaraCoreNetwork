"""
Tests for the knowledge-base chunker — pure function, no DB.
"""
import signal
from contextlib import contextmanager

import pytest

from app.services.kb_ingestion import CHUNK_OVERLAP, CHUNK_SIZE, _chunk_text


@contextmanager
def fail_after(seconds: int):
    """Turn an infinite loop into a test failure instead of a hung suite."""

    def _timeout(signum, frame):
        raise TimeoutError(f"did not finish within {seconds}s")

    previous = signal.signal(signal.SIGALRM, _timeout)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


@pytest.mark.parametrize(
    "text",
    [
        "word " * 300,  # no sentence boundaries, longer than one chunk
        "Sentence one. " * 200,  # many boundaries
        "x" * (CHUNK_SIZE + 1),  # just over one chunk
        "x" * CHUNK_SIZE,  # exactly one chunk
        "short text",
    ],
    ids=["no-boundaries", "sentences", "chunk-plus-one", "exact-chunk", "short"],
)
def test_chunk_text_terminates(text):
    with fail_after(2):
        chunks = _chunk_text(text)
    assert chunks
    assert len(chunks) <= len(text) // (CHUNK_SIZE - CHUNK_OVERLAP) + 2


def test_chunk_text_empty():
    assert _chunk_text("") == []


def test_chunk_text_covers_whole_text():
    text = "".join(f"{i:04d} " for i in range(400))
    with fail_after(2):
        chunks = _chunk_text(text)
    assert chunks[0].startswith("0000")
    assert chunks[-1].endswith("0399")
    for a, b in zip(chunks, chunks[1:], strict=False):
        assert len(a) <= CHUNK_SIZE
        assert b[:20] in a  # consecutive chunks overlap


def test_chunk_text_overlap_not_smaller_than_chunk():
    """A misconfigured overlap must not stall the loop."""
    with fail_after(2):
        chunks = _chunk_text("abcdefghij" * 10, chunk_size=10, overlap=10)
    assert chunks
