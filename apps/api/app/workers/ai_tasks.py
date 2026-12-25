"""
The AI tasks: thin, the work is in `app/ai_review/`. Their names and arguments
stay as they are, because jobs queued before an upgrade still use them.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.ai_review.metadata import run_extraction
from app.ai_review.reviews import run_review
from app.workers.celery_app import celery_app


def _run(task, work: Callable[..., dict[str, Any]], args, kwargs) -> dict[str, Any]:
    """`work` raises only when it should be tried again."""
    last_try = task.request.retries >= task.max_retries
    try:
        return work(*args, **kwargs, last_try=last_try)
    except Exception as exc:
        raise task.retry(exc=exc)


@celery_app.task(
    name="app.workers.ai_tasks.run_full_review",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    acks_late=True,
)
def run_full_review(self, *args, **kwargs) -> dict[str, Any]:
    return _run(self, run_review, args, kwargs)


@celery_app.task(
    name="app.workers.ai_tasks.extract_metadata",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    acks_late=True,
)
def extract_metadata(self, *args, **kwargs) -> dict[str, Any]:
    return _run(self, run_extraction, args, kwargs)
