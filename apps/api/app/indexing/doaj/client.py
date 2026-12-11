"""
DOAJ API v4 article routes (task X12), from https://doaj.org/docs/api/ and
https://doaj.org/api/swagger.json (checked 2026-11-18):

- create: POST {base}/api/articles?api_key=…, 201 with {"id", "location", "status"}
- update: PUT  {base}/api/articles/{id}?api_key=…, 204; 404 if it's gone

The key goes in the query string, the only way DOAJ takes it, so httpx's
request log is redacted (http_logs). 401/403 mean a wrong key, or an ISSN
that isn't one of the account's journals in DOAJ: DoajRefusedError with a
message saying so. Other 4xx are refusals with DOAJ's text. 429, 5xx and
network errors raise httpx errors for the caller to retry.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.core.config import settings
from app.indexing import http_logs

TIMEOUT = httpx.Timeout(30.0)
# Tests swap in an httpx.MockTransport; None is the real network
TRANSPORT: httpx.AsyncBaseTransport | None = None
http_logs.install()

KEY_MESSAGE = (
    "DOAJ refused the request (HTTP {status}). Check your DOAJ API key in the "
    "indexing settings, and that this journal's ISSN is in DOAJ under that "
    "key's account."
)


class DoajRefusedError(Exception):
    def __init__(self, message: str, text: str) -> None:
        super().__init__(message)
        self.message = message
        self.text = text


class DoajNotFoundError(Exception):
    """An update for an article DOAJ no longer has."""


def _check(response: httpx.Response) -> None:
    if response.status_code == 429 or response.status_code >= 500:
        response.raise_for_status()  # HTTPStatusError: retried
    if response.status_code in (401, 403):
        raise DoajRefusedError(
            KEY_MESSAGE.format(status=response.status_code), response.text
        )
    if response.status_code >= 400:
        raise DoajRefusedError(
            f"DOAJ refused the article (HTTP {response.status_code}): {response.text}",
            response.text,
        )


async def create(payload: dict[str, Any], api_key: str) -> tuple[str, str]:
    """(DOAJ's article id, its response text)."""
    async with httpx.AsyncClient(timeout=TIMEOUT, transport=TRANSPORT) as client:
        response = await client.post(
            f"{settings.doaj_base_url}/api/articles",
            params={"api_key": api_key},
            json=payload,
        )
    _check(response)
    return response.json()["id"], response.text


async def update(article_id: str, payload: dict[str, Any], api_key: str) -> str:
    async with httpx.AsyncClient(timeout=TIMEOUT, transport=TRANSPORT) as client:
        response = await client.put(
            f"{settings.doaj_base_url}/api/articles/{article_id}",
            params={"api_key": api_key},
            json=payload,
        )
    if response.status_code == 404:
        raise DoajNotFoundError(article_id)
    _check(response)
    return response.text
