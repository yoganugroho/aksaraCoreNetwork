"""
Security utilities — JWT creation/verification, bcrypt hashing.
All crypto operations are centralized here and never duplicated elsewhere.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from jwt import PyJWTError as JWTError
from passlib.context import CryptContext

from app.core.config import settings

# bcrypt password hashing
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


# ---------------------------------------------------------------------------
# Password Hashing
# ---------------------------------------------------------------------------


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password with bcrypt."""
    return pwd_context.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a bcrypt hash."""
    return pwd_context.verify(plain_password, hashed_password)


# ---------------------------------------------------------------------------
# JWT Tokens
# ---------------------------------------------------------------------------


def _create_token(
    data: dict[str, Any],
    expires_delta: timedelta,
    token_type: str,
) -> str:
    """Internal: create a signed JWT token."""
    payload = data.copy()
    now = datetime.now(UTC)
    expire = now + expires_delta
    payload.update(
        {
            "iat": now,
            "exp": expire,
            "type": token_type,
        }
    )
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def create_access_token(user_id: str) -> str:
    """Create a short-lived access token (15 minutes by default)."""
    return _create_token(
        # jti: tokens minted in the same second must still differ, or a
        # rotated/blacklisted token would be handed straight back.
        data={"sub": user_id, "jti": uuid.uuid4().hex},
        expires_delta=timedelta(minutes=settings.access_token_expire_minutes),
        token_type="access",
    )


def create_refresh_token(user_id: str) -> str:
    """Create a long-lived refresh token (30 days by default)."""
    return _create_token(
        data={"sub": user_id, "jti": uuid.uuid4().hex},
        expires_delta=timedelta(days=settings.refresh_token_expire_days),
        token_type="refresh",
    )


def create_file_download_token(
    file_id: uuid.UUID, user_id: uuid.UUID, expires_delta: timedelta
) -> str:
    """A short-lived link for one file and one user (SPEC-files R3). Its own
    type, so the access and refresh decoders refuse it."""
    return _create_token(
        data={"sub": str(file_id), "uid": str(user_id)},
        expires_delta=expires_delta,
        token_type="file_download",
    )


def decode_file_download_token(token: str) -> tuple[uuid.UUID, uuid.UUID]:
    """(file_id, user_id). Raises JWTError if invalid, expired or another type."""
    payload = decode_token(token)
    if payload.get("type") != "file_download":
        raise JWTError("Invalid token type")
    try:
        return uuid.UUID(payload["sub"]), uuid.UUID(payload["uid"])
    except (KeyError, TypeError, ValueError) as exc:
        raise JWTError("Invalid file download token") from exc


def decode_token(token: str) -> dict[str, Any]:
    """
    Decode and validate a JWT token.
    Raises JWTError if token is invalid or expired.
    """
    return jwt.decode(
        token,
        settings.secret_key,
        algorithms=[settings.algorithm],
    )


def issued_before(token: str, cutoff: datetime | None) -> bool:
    """
    Whether a token that already decoded cleanly predates the user's
    tokens_valid_after cutoff (SPEC-identity R1).

    iat has one-second resolution, so a token issued in the same second as
    the cutoff counts as before it. That errs toward signing someone out,
    never toward keeping a pre-reset token alive.
    """
    if cutoff is None:
        return False
    iat = decode_token(token).get("iat")
    return not isinstance(iat, int | float) or iat < cutoff.timestamp()


def decode_access_token(token: str) -> str:
    """
    Decode access token, verify type, return user_id (sub claim).
    Raises JWTError on failure.
    """
    payload = decode_token(token)
    if payload.get("type") != "access":
        raise JWTError("Invalid token type")
    sub: str | None = payload.get("sub")
    if sub is None:
        raise JWTError("Token missing subject claim")
    return sub


def decode_refresh_token(token: str) -> str:
    """
    Decode refresh token, verify type, return user_id (sub claim).
    Raises JWTError on failure.
    """
    payload = decode_token(token)
    if payload.get("type") != "refresh":
        raise JWTError("Invalid token type")
    sub: str | None = payload.get("sub")
    if sub is None:
        raise JWTError("Token missing subject claim")
    return sub
