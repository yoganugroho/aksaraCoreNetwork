"""
ROR organisation lookup (SPEC-submissions decision 3): the server asks the
public ROR API with the typed text and nothing else. Results are cached in
Redis for a day. Any failure (timeout, error status, bad JSON) gives an
empty list, so the author falls back to free text.
"""

from __future__ import annotations

import json
import logging

import httpx
import redis.asyncio as aioredis

from app.core.config import settings
from app.submissions.validators import check_ror

logger = logging.getLogger(__name__)

CACHE_TTL = 86400  # seconds: one day
TIMEOUT = 3.0  # seconds
LIMIT = 10  # results returned


def _parse(body: object) -> list[dict]:
    """ROR v2 items → [{id, name, country}]; entries without a valid id or name are dropped."""
    items = body.get("items") if isinstance(body, dict) else None
    out: list[dict] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            ror_id = check_ror(str(item.get("id", "")))
        except ValueError:
            continue
        names = [n for n in item.get("names") or [] if isinstance(n, dict)]
        display = next(
            (n for n in names if "ror_display" in (n.get("types") or [])),
            names[0] if names else None,
        )
        name = display.get("value") if display else None
        if not isinstance(name, str) or not name.strip():
            continue
        country = None
        for loc in item.get("locations") or []:
            details = loc.get("geonames_details") if isinstance(loc, dict) else None
            if isinstance(details, dict) and details.get("country_name"):
                country = details["country_name"]
                break
        out.append({"id": ror_id, "name": name.strip(), "country": country})
        if len(out) == LIMIT:
            break
    return out


async def search(
    q: str,
    redis: aioredis.Redis,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[dict]:
    q = " ".join(q.split())
    if len(q) < 2:
        return []
    key = f"ror:search:{q.lower()}"
    cached = await redis.get(key)
    if cached is not None:
        return json.loads(cached)
    try:
        async with httpx.AsyncClient(transport=transport, timeout=TIMEOUT) as client:
            resp = await client.get(settings.ror_api_url, params={"query": q})
        resp.raise_for_status()
        results = _parse(resp.json())
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("ror.search.failed: %s", type(exc).__name__)
        return []
    await redis.set(key, json.dumps(results), ex=CACHE_TTL)
    return results
