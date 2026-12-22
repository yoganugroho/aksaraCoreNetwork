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
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser

router = APIRouter()

SSE_KEEPALIVE_INTERVAL = 15  # seconds between keepalive pings
SSE_MAX_DURATION = 600  # max 10 minutes per connection


async def _sse_event_generator(job_id: str, owner_id: str):
    """
    Subscribe to Redis pub/sub channel for the given job and yield SSE events.
    Automatically closes after review_complete/review_failed or timeout.
    """
    import redis.asyncio as aioredis

    # First check job ownership via a quick DB query
    # (we do this sync-style to avoid passing db session into generator)
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.core.config import settings
    from app.core.config import settings as cfg
    from app.models.ai_job import AIJob, AIJobStatus

    engine = create_engine(cfg.database_url_sync)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        job_uuid = uuid.UUID(job_id)
        owner_uuid = uuid.UUID(owner_id)
        job = db.get(AIJob, job_uuid)
        if job is None:
            yield f"event: error\ndata: {json.dumps({'error': 'Job not found'})}\n\n"
            return
        if job.assignment_id is not None or (
            job.manuscript and job.manuscript.owner_id != owner_uuid
        ):
            yield f"event: error\ndata: {json.dumps({'error': 'Forbidden'})}\n\n"
            return

        # If job is already done, stream the final state immediately
        if job.status in (AIJobStatus.SUCCESS, AIJobStatus.FAILED):
            payload = {
                "job_id": job_id,
                "status": job.status.value,
                "result": job.result if job.status == AIJobStatus.SUCCESS else None,
                "error": job.error_message
                if job.status == AIJobStatus.FAILED
                else None,
            }
            event_type = (
                "review_complete"
                if job.status == AIJobStatus.SUCCESS
                else "review_failed"
            )
            yield f"event: {event_type}\ndata: {json.dumps(payload)}\n\n"
            return
    finally:
        db.close()
        engine.dispose()

    # Subscribe to Redis pub/sub
    redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    pubsub = redis.pubsub()
    channel = f"reviewerintel:job:{job_id}"
    await pubsub.subscribe(channel)

    elapsed = 0
    try:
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

    # Sign-in is checked; don't hold its connection for the whole stream
    await db.close()
    return StreamingResponse(
        _sse_event_generator(job_id, str(current_user.id)),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # Disable Nginx buffering
            "Connection": "keep-alive",
        },
    )
