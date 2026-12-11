"""The public demo's nightly reset (docs/design/demo-mode.md §5.4)."""

import asyncio

from app.core.config import settings
from app.workers.celery_app import celery_app


@celery_app.task(name="app.workers.demo_tasks.nightly_reset")
def nightly_reset() -> str:
    # Scheduled on every install; only a demo with DEMO_AUTO_RESET acts.
    if not (settings.feature_demo_mode and settings.demo_auto_reset):
        return "skipped"
    from app.demo.seed import run

    asyncio.run(run(reset=True))
    return "reset"
