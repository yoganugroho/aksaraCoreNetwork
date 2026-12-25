"""The reviewer pool's polling (SPEC-pool-connector R6): every 5 minutes,
each connected journal's ARN event queue, through the webhook handler."""

import asyncio
import logging
import uuid

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


async def _poll() -> dict:
    from app.pool_connector.webhooks import poll_all

    engine = create_async_engine(settings.database_url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            return await poll_all(db)
    finally:
        await engine.dispose()


@celery_app.task(name="app.workers.pool_tasks.poll_events")
def poll_events() -> dict:
    return asyncio.run(_poll())


async def call_arn(
    db, journal_id: str, job_id: str, action: str, body: dict | None
) -> str:
    """One call to ARN for a job: "sent", "refused" (a 4xx or no connection,
    not retried), or raises ArnError to be retried."""
    from app.models.pool import PoolJob, PoolJobStatus
    from app.pool_connector.client import ArnClient, ArnError

    statuses = {s.value.lower(): s.value for s in PoolJobStatus}
    try:
        arn = await ArnClient.for_journal(db, uuid.UUID(journal_id))
        answer = await arn.request("POST", f"/jobs/{job_id}/{action}", json=body)
    except ArnError as exc:
        retry = exc.status is None or exc.status >= 500 or exc.status == 429
        if retry and exc.code not in ("not_configured", "not_connected"):
            raise
        logger.warning("pool: ARN refused %s for job %s: %s", action, job_id, exc.code)
        return "refused"
    job = await db.get(PoolJob, uuid.UUID(job_id))
    status = statuses.get(str(answer.get("status", "")).lower())
    if job is not None and status:
        job.status = status
    await db.commit()
    return "sent"


async def _tell(journal_id: str, job_id: str, action: str, body: dict | None) -> str:
    engine = create_async_engine(settings.database_url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            return await call_arn(db, journal_id, job_id, action, body)
    finally:
        await engine.dispose()


@celery_app.task(
    name="app.workers.pool_tasks.tell_arn",
    bind=True,
    # 1, 2, 4... minutes, then hourly: three days in all. These calls pay a
    # reviewer or free the journal's money, so they outlast a long outage.
    max_retries=78,
)
def tell_arn(self, journal_id: str, job_id: str, action: str, body: dict | None) -> str:
    """ARN calls other modules set off (app/pool_connector/hooks.py),
    retried with backoff while ARN can't be reached."""
    from app.pool_connector.client import ArnError

    try:
        return asyncio.run(_tell(journal_id, job_id, action, body))
    except ArnError as exc:
        if self.request.retries >= self.max_retries:
            logger.error("pool: gave up on %s for job %s: %s", action, job_id, exc.code)
            raise
        raise self.retry(exc=exc, countdown=min(3600, 60 * 2**self.request.retries))
