"""
Evals (SPEC-ai-gateway R7). Not part of `pytest` / `make test-api`
(testpaths is tests/); run them with `make eval`.

No database or Redis: ledger rows are collected in memory for the report,
and job progress events are dropped. Settings only need placeholder values,
set here before any app import (the root .env still wins where it sets them).
"""

import os

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://eval:eval@localhost/eval")
os.environ.setdefault(
    "DATABASE_URL_SYNC", "postgresql+psycopg2://eval:eval@localhost/eval"
)
os.environ.setdefault("SECRET_KEY", "eval-secret-key-not-for-production-at-least-32")
os.environ.setdefault("ENCRYPTION_KEY", "7Mdc1oBLRfIg57N-V5C894LKOLyKavcPI4T_xWPgGiE=")

import pytest  # noqa: E402

from evals.harness import LedgerCapture, eval_key  # noqa: E402


@pytest.fixture
def ledger_rows(monkeypatch) -> LedgerCapture:
    """Every ledger row the gateway would have written, kept in memory."""
    from app.ai_gateway import ledger

    capture = LedgerCapture()
    monkeypatch.setattr(ledger, "record", capture.record)
    return capture


@pytest.fixture
def offline_pipeline(monkeypatch):
    """The review pipeline without Redis events or the personal knowledge base."""
    from app.core.config import settings
    from app.services import rag_retrieval
    from app.workers import ai_tasks

    monkeypatch.setattr(settings, "feature_ai_reviewer", True)
    monkeypatch.setattr(ai_tasks, "_publish_event", lambda *a, **k: None)
    monkeypatch.setattr(rag_retrieval, "retrieve_context", lambda **kw: "")


@pytest.fixture
def key():
    """The fake provider by default; EVAL_PROVIDER etc. for a real one."""
    return eval_key()
