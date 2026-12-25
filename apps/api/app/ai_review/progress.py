"""Live progress of a job, over Redis to `routers/jobs_stream.py`."""

from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)


def publish(job_id: str, event_type: str, payload: dict) -> None:
    """
    Publish a job progress event to Redis pub/sub channel.
    Channel: reviewerintel:job:{job_id}
    """
    try:
        import redis

        from app.core.config import settings

        r = redis.from_url(settings.redis_url, decode_responses=True)
        message = json.dumps({"event": event_type, "job_id": job_id, **payload})
        r.publish(f"reviewerintel:job:{job_id}", message)
    except Exception as e:
        logger.warning(f"[{job_id}] Failed to publish event '{event_type}': {e}")
