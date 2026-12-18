"""
The only code that calls Aksara Reviewer Network (SPEC-pool-connector R1).
The contract is ARN's pool-api.yaml (a copy: tests/fixtures/arn_pool_api.yaml).

Every call is made for one journal, with that journal's own key: a client is
built with `ArnClient.for_journal(db, journal_id)`, and there is no other way
to get one. Journals on one install can belong to different ARN accounts, so
a key is never shared or chosen any other way.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.secrets import decrypt_secret
from app.models.pool import ConnectionStatus, JournalPoolConnection, PoolSettings

API = "/api/v1"
TIMEOUT = 15


class ArnError(Exception):
    """ARN said no, or couldn't be reached. `code` is ARN's stable error code
    (pool-api.yaml Error), or one of ours: `not_configured`, `not_connected`,
    `unreachable`, `bad_response`."""

    def __init__(self, code: str, message: str, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _http() -> httpx.AsyncClient:
    """Tests replace this with a client wired to the fake ARN."""
    return httpx.AsyncClient(timeout=TIMEOUT)


@dataclass
class ArnClient:
    db: AsyncSession
    connection: JournalPoolConnection
    base_url: str
    _key: str

    @classmethod
    async def for_journal(cls, db: AsyncSession, journal_id: uuid.UUID) -> ArnClient:
        """A client carrying this journal's key. Refused if ARN's address isn't
        set or the journal isn't connected."""
        settings_row = await db.get(PoolSettings, 1)
        if settings_row is None:
            raise ArnError("not_configured", "Aksara Review's address isn't set.")
        connection = await db.get(JournalPoolConnection, journal_id)
        if connection is None or connection.status != ConnectionStatus.CONNECTED.value:
            raise ArnError(
                "not_connected", "This journal isn't connected to Aksara Review."
            )
        return cls(
            db=db,
            connection=connection,
            base_url=settings_row.arn_base_url,
            _key=decrypt_secret(connection.key_encrypted),
        )

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{API}{path}"
        try:
            async with _http() as http:
                response = await http.request(
                    method,
                    url,
                    json=json,
                    params=params,
                    headers={"Authorization": f"Bearer {self._key}"},
                )
        except httpx.HTTPError as exc:
            raise ArnError(
                "unreachable",
                f"Aksara Review couldn't be reached ({type(exc).__name__}).",
            ) from exc
        try:
            body = response.json() if response.content else {}
        except ValueError as exc:
            raise ArnError(
                "bad_response",
                "Aksara Review answered with something unreadable.",
                response.status_code,
            ) from exc
        if not response.is_success:
            raise ArnError(
                str(body.get("code") or "arn_error"),
                str(
                    body.get("message")
                    or f"Aksara Review answered {response.status_code}."
                ),
                response.status_code,
            )
        self.connection.last_success_at = datetime.now(UTC)
        return body

    async def ping(self) -> dict[str, Any]:
        """The key works: the journal's name and country as ARN has them."""
        return await self.request("GET", "/ping")
