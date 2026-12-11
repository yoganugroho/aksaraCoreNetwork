"""peer-review background work (SPEC-peer-review R3): the daily reminders."""

import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.workers.celery_app import celery_app


async def _send() -> dict:
    from app.peer_review.reminders import send_reminders

    engine = create_async_engine(settings.database_url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            sent = await send_reminders(db)
            return vars(sent)
    finally:
        await engine.dispose()


@celery_app.task(name="app.workers.peer_review_tasks.send_reminders")
def send_reminders() -> dict:
    return asyncio.run(_send())
