"""
submissions background work (SPEC-submissions R5): a daily sweep that returns
drafts whose co-author links expired unanswered, and tells the submitter.
"""

import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.workers.celery_app import celery_app


async def _expire() -> int:
    from app.submissions.coauthors import expire_waits

    engine = create_async_engine(settings.database_url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            return await expire_waits(db)
    finally:
        await engine.dispose()


@celery_app.task(name="app.workers.submission_tasks.expire_coauthor_confirmations")
def expire_coauthor_confirmations() -> int:
    return asyncio.run(_expire())
