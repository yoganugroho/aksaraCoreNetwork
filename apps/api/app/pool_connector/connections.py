"""
ARN's address and each journal's connection (SPEC-pool-connector R1).

- ARN's base URL is the install's, set by a super admin. It holds no key.
- A journal's key and webhook secret come from the journal's ARN account and
  are stored encrypted with ENCRYPTION_KEY. Neither is ever returned: the
  view shows the key's last four characters and the last successful call.
- Testing calls ARN's ping with the journal's key and writes nothing else
  (the client notes the successful call).
- Disconnecting forgets the key and secret; past jobs stay, read-only, since
  no client can be built for the journal until it connects again.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.secrets import encrypt_secret
from app.models.pool import ConnectionStatus, JournalPoolConnection, PoolSettings
from app.pool_connector.client import ArnClient

# Plain http is only for an ARN on this machine (development); the key travels
# in every request
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class BadBaseURLError(ValueError):
    pass


def clean_base_url(value: str) -> str:
    """ARN's address without a trailing slash or the API path. https, or http
    to this machine."""
    value = value.strip().rstrip("/")
    if value.endswith("/api/v1"):
        value = value[: -len("/api/v1")]
    parts = urlsplit(value)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise BadBaseURLError(
            "Give Aksara Review's address, like https://reviewer.aksara.science."
        )
    if parts.scheme == "http" and parts.hostname not in LOCAL_HOSTS:
        raise BadBaseURLError("Aksara Review's address must use https.")
    if parts.query or parts.fragment or parts.username or parts.password:
        raise BadBaseURLError(
            "Aksara Review's address can't carry a query, fragment or login."
        )
    return value


async def base_url(db: AsyncSession) -> str | None:
    row = await db.get(PoolSettings, 1)
    return row.arn_base_url if row else None


async def set_base_url(db: AsyncSession, value: str) -> str:
    url = clean_base_url(value)
    row = await db.get(PoolSettings, 1)
    if row is None:
        db.add(PoolSettings(id=1, arn_base_url=url))
    else:
        row.arn_base_url = url
    await db.flush()
    return url


@dataclass(frozen=True)
class ConnectionView:
    connected: bool
    key_last4: str | None
    last_success_at: datetime | None
    connected_at: datetime | None


def view(connection: JournalPoolConnection | None) -> ConnectionView:
    if connection is None or connection.status != ConnectionStatus.CONNECTED.value:
        return ConnectionView(False, None, None, None)
    return ConnectionView(
        True, connection.key_last4, connection.last_success_at, connection.updated_at
    )


async def connect(
    db: AsyncSession,
    journal_id: uuid.UUID,
    *,
    key: str,
    webhook_secret: str,
    user_id: uuid.UUID,
) -> JournalPoolConnection:
    """Store a new key and secret, replacing any earlier ones (a rotation
    pastes the new key here)."""
    connection = await db.get(JournalPoolConnection, journal_id)
    if connection is None:
        connection = JournalPoolConnection(journal_id=journal_id)
        db.add(connection)
    connection.key_encrypted = encrypt_secret(key)
    connection.webhook_secret_encrypted = encrypt_secret(webhook_secret)
    connection.key_last4 = key[-4:]
    connection.status = ConnectionStatus.CONNECTED.value
    connection.last_success_at = None
    connection.connected_by = user_id
    await db.flush()
    await db.refresh(connection)
    return connection


async def test(db: AsyncSession, journal_id: uuid.UUID) -> dict:
    """ARN's ping with the journal's key: what ARN knows the journal as."""
    return await (await ArnClient.for_journal(db, journal_id)).ping()


async def disconnect(db: AsyncSession, journal_id: uuid.UUID) -> None:
    connection = await db.get(JournalPoolConnection, journal_id)
    if connection is None:
        return
    connection.status = ConnectionStatus.DISCONNECTED.value
    # Nothing to call ARN with any more
    connection.key_encrypted = ""
    connection.webhook_secret_encrypted = ""
    await db.flush()
