"""
Single-use action tokens for links in emails (SPEC-notifications R3).

The raw token is returned once by issue_action_token and goes into the email;
only its SHA-256 hash is stored. None of these functions commit: the caller
owns the transaction.
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.action_token import ActionToken

DEFAULT_ACTION_TOKEN_TTL = timedelta(days=14)


class TokenInvalid(Exception):  # noqa: N818 (name fixed by SPEC-notifications R3)
    """Unknown, wrong-purpose, expired, used or revoked: one error for all,
    so callers can't leak which."""

    def __init__(self) -> None:
        super().__init__("Invalid or expired link.")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _usable(token: str, purpose: str) -> list[ColumnElement[bool]]:
    return [
        ActionToken.token_hash == _hash(token),
        ActionToken.purpose == purpose,
        ActionToken.used_at.is_(None),
        ActionToken.revoked_at.is_(None),
        ActionToken.expires_at > datetime.now(UTC),
    ]


def issue_action_token(
    db: AsyncSession,
    *,
    purpose: str,
    subject_id: uuid.UUID,
    email: str,
    expires_in: timedelta = DEFAULT_ACTION_TOKEN_TTL,
) -> str:
    """Add a token row to the caller's session and return the raw token."""
    token = secrets.token_urlsafe(32)
    db.add(
        ActionToken(
            token_hash=_hash(token),
            purpose=purpose,
            subject_id=subject_id,
            email=email,
            expires_at=datetime.now(UTC) + expires_in,
        )
    )
    return token


async def peek_action_token(
    db: AsyncSession, *, token: str, purpose: str
) -> ActionToken:
    """Validate without using it (for "Accept or decline?" pages)."""
    row = (
        await db.execute(
            select(ActionToken)
            .where(*_usable(token, purpose))
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise TokenInvalid
    return row


async def redeem_action_token(
    db: AsyncSession, *, token: str, purpose: str
) -> ActionToken:
    """Mark used and return it.

    One conditional UPDATE, so of two concurrent redeems only one matches:
    the second waits on the row lock, then finds used_at already set.
    """
    row = (
        await db.execute(
            update(ActionToken)
            .where(*_usable(token, purpose))
            .values(used_at=datetime.now(UTC))
            .returning(ActionToken)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise TokenInvalid
    return row


async def revoke_action_tokens(
    db: AsyncSession, *, purpose: str, subject_id: uuid.UUID
) -> int:
    """Revoke every unused, unrevoked token for this subject. Returns the count."""
    result = await db.execute(
        update(ActionToken)
        .where(
            ActionToken.purpose == purpose,
            ActionToken.subject_id == subject_id,
            ActionToken.used_at.is_(None),
            ActionToken.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
    )
    return result.rowcount
