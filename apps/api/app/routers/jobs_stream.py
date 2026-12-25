"""
SSE jobs stream router — real-time review progress via Server-Sent Events.

Endpoint:
    GET /jobs/{job_id}/stream  — SSE stream for review progress events

Events published by the Celery worker via Redis pub/sub:
    - review_started
    - agent_started
    - agent_completed
    - review_complete
    - review_failed
"""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser

router = APIRouter()

SSE_KEEPALIVE_INTERVAL = 15  # seconds between keepalive pings
SSE_MAX_DURATION = 600  # max 10 minutes per connection


async def _sse_event_generator(job_id: str, owner_id: uuid.UUID, db: AsyncSession):
    """
    Subscribe to Redis pub/sub channel for the given job and yield SSE events.
    Automatically closes after review_complete/review_failed or timeout.
    """
    import redis.asyncio as aioredis

    from app.core.config import settings
    from app.models.ai_job import AIJob, AIJobStatus
    from app.models.manuscript import Manuscript

    redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    pubsub = redis.pubsub()
    channel = f"reviewerintel:job:{job_id}"

    elapsed = 0
    try:
        # Subscribe, then read the job: a review that ends in between is
        # either in its status or in the channel.
        await pubsub.subscribe(channel)
        found = (
            await db.execute(
                select(AIJob, Manuscript.owner_id)
                .join(Manuscript, Manuscript.id == AIJob.manuscript_id)
                .where(AIJob.id == uuid.UUID(job_id))
                .execution_options(populate_existing=True)
            )
        ).one_or_none()
        await db.close()  # not held for the whole stream
        if found is None:
            yield f"event: error\ndata: {json.dumps({'error': 'Job not found'})}\n\n"
            return
        job, job_owner_id = found
        if job.assignment_id is not None or job_owner_id != owner_id:
            yield f"event: error\ndata: {json.dumps({'error': 'Forbidden'})}\n\n"
            return

        # If job is already done, stream the final state immediately
        if job.status in (AIJobStatus.SUCCESS, AIJobStatus.FAILED):
            succeeded = job.status == AIJobStatus.SUCCESS
            payload = {
                "job_id": job_id,
                "status": job.status.value,
                "result": job.result if succeeded else None,
                "error": None if succeeded else job.error_message,
            }
            event_type = "review_complete" if succeeded else "review_failed"
            yield f"event: {event_type}\ndata: {json.dumps(payload)}\n\n"
            return

        while elapsed < SSE_MAX_DURATION:
            # Non-blocking get with short timeout
            message = await pubsub.get_message(
                ignore_subscribe_messages=True, timeout=1.0
            )

            if message and message.get("type") == "message":
                data = message.get("data", "{}")
                try:
                    payload = json.loads(data)
                    event_type = payload.pop("event", "update")
                    yield f"event: {event_type}\ndata: {json.dumps(payload)}\n\n"

                    # End stream on terminal events
                    if event_type in ("review_complete", "review_failed"):
                        break
                except Exception:
                    yield f"event: raw\ndata: {data}\n\n"
            else:
                elapsed += 1
                if elapsed % SSE_KEEPALIVE_INTERVAL == 0:
                    yield ": keepalive\n\n"
    finally:
        await pubsub.unsubscribe(channel)
        await pubsub.close()
        await redis.aclose()


@router.get(
    "/{job_id}/stream",
    summary="Stream review progress events via SSE",
    response_class=StreamingResponse,
)
async def stream_job_events(
    job_id: str,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """
    Server-Sent Events stream for a review job.

    Connect and receive real-time events as the multi-agent review runs.
    Events: `review_started`, `agent_started`, `agent_completed`,
            `review_complete`, `review_failed`.

    The stream closes automatically when the review finishes.
    """
    try:
        uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid job_id format",
        )

    owner_id = current_user.id
    # Sign-in is checked; don't hold its connection for the whole stream
    await db.close()
    return StreamingResponse(
        _sse_event_generator(job_id, owner_id, db),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # Disable Nginx buffering
            "Connection": "keep-alive",
        },
    )
