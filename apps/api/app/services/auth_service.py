"""
Auth Service — all authentication business logic.
Routes call this; this calls repositories. No DB queries here directly.
"""

import hashlib
from datetime import UTC, datetime, timedelta

import redis.asyncio as aioredis
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    hash_password,
    issued_before,
    verify_password,
)
from app.models.user import User
from app.notifications.types import NotificationType
from app.repositories.user_repository import UserRepository
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse
from app.schemas.user import UserRead
from app.services.action_tokens import (
    TokenInvalid,
    issue_action_token,
    redeem_action_token,
    revoke_action_tokens,
)
from app.services.notification_service import notify
from app.submissions.service import problem

# SPEC-identity R2
PASSWORD_RESET_PURPOSE = "password_reset"
PASSWORD_RESET_TTL = timedelta(hours=1)
RESET_EMAILS_PER_ADDRESS_PER_HOUR = 3

# SPEC-identity R3
EMAIL_VERIFICATION_PURPOSE = "email_verification"
EMAIL_VERIFICATION_TTL = timedelta(hours=48)
VERIFY_EMAILS_PER_ADDRESS_PER_HOUR = 3


def _invalid_link() -> HTTPException:
    """One error for every bad reset or verification link, so callers can't
    tell which case it was."""
    return problem(
        400,
        "invalid-or-expired-link",
        "Invalid or Expired Link",
        "This link is invalid or has expired. Request a new one.",
    )


async def _over_hourly_limit(
    redis: aioredis.Redis, prefix: str, email: str, limit: int
) -> bool:
    """Count one email to this address this hour; True once past the limit.
    The key holds a hash, not the address."""
    key = prefix + hashlib.sha256(email.lower().encode()).hexdigest()
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, 3600)
    return count > limit


class AuthService:
    def __init__(self, db: AsyncSession, redis: aioredis.Redis) -> None:
        self.db = db
        self.redis = redis
        self.repo = UserRepository(db)

    # -----------------------------------------------------------------------
    # Register
    # -----------------------------------------------------------------------

    async def register(self, payload: RegisterRequest) -> UserRead:
        existing = await self.repo.get_by_email(payload.email)
        if existing:
            raise problem(
                409,
                "conflict",
                "Email Already Registered",
                f"A user with email '{payload.email}' already exists.",
            )

        hashed = await run_in_threadpool(hash_password, payload.password)
        user = await self.repo.create(
            email=payload.email,
            hashed_password=hashed,
            full_name=payload.full_name,
            affiliation=payload.affiliation,
        )
        await self._send_verification(user)
        await self.db.commit()  # queues the email
        return UserRead.model_validate(user)

    async def create_verified(self, payload: RegisterRequest) -> User:
        """
        An account for an address the caller has already proven, such as a
        reviewer invitation link sent to it (SPEC-peer-review decision 2): no
        verification email. The caller commits.
        """
        if await self.repo.get_by_email(payload.email):
            raise problem(
                409,
                "conflict",
                "Email Already Registered",
                "This address already has an account: sign in instead.",
            )
        user = await self.repo.create(
            email=payload.email,
            hashed_password=await run_in_threadpool(hash_password, payload.password),
            full_name=payload.full_name,
            affiliation=payload.affiliation,
        )
        user.is_verified = True
        return user

    # -----------------------------------------------------------------------
    # Login
    # -----------------------------------------------------------------------

    async def login(self, payload: LoginRequest) -> TokenResponse:
        user = await self.repo.get_by_email(payload.email)

        if user is None or not await run_in_threadpool(
            verify_password, payload.password, user.hashed_password
        ):
            raise problem(
                401,
                "invalid-credentials",
                "Invalid Credentials",
                "Incorrect email or password.",
            )

        if not user.is_active:
            raise problem(
                403,
                "inactive",
                "Account Inactive",
                "Your account has been deactivated.",
            )

        return self.issue_tokens(user)

    @staticmethod
    def issue_tokens(user: User) -> TokenResponse:
        """A new access and refresh token for user (password or ORCID login)."""
        return TokenResponse(
            access_token=create_access_token(str(user.id)),
            refresh_token=create_refresh_token(str(user.id)),
            expires_in=settings.access_token_expire_minutes * 60,
        )

    # -----------------------------------------------------------------------
    # Refresh Token
    # -----------------------------------------------------------------------

    async def refresh(self, refresh_token: str) -> TokenResponse:
        invalid_exc = problem(
            401,
            "invalid-token",
            "Invalid Refresh Token",
            "Refresh token is invalid, expired, or has been revoked.",
        )

        from app.core.security import JWTError

        try:
            user_id_str = decode_refresh_token(refresh_token)
        except JWTError:
            raise invalid_exc

        # Rotation: atomically claim the old token by blacklisting it. SET NX
        # fails if it is already blacklisted (revoked, or used by a
        # concurrent refresh), so each refresh token is redeemed at most once.
        claimed = await self.redis.set(
            f"blacklist:refresh:{refresh_token}",
            "revoked",
            ex=settings.refresh_token_expire_days * 86400,
            nx=True,
        )
        if not claimed:
            raise invalid_exc

        user = await self.repo.get_by_email(
            user_id_str
        ) or await self._get_user_by_id_str(user_id_str)
        if (
            user is None
            or not user.is_active
            or issued_before(refresh_token, user.tokens_valid_after)
        ):
            raise invalid_exc

        new_access = create_access_token(user_id_str)
        new_refresh = create_refresh_token(user_id_str)

        return TokenResponse(
            access_token=new_access,
            refresh_token=new_refresh,
            expires_in=settings.access_token_expire_minutes * 60,
        )

    # -----------------------------------------------------------------------
    # Logout
    # -----------------------------------------------------------------------

    async def logout(self, access_token: str | None, refresh_token: str | None) -> None:
        """Blacklist both tokens in Redis."""
        if access_token:
            await self.redis.setex(
                f"blacklist:access:{access_token}",
                settings.access_token_expire_minutes * 60,
                "revoked",
            )
        if refresh_token:
            await self.redis.setex(
                f"blacklist:refresh:{refresh_token}",
                settings.refresh_token_expire_days * 86400,
                "revoked",
            )

    # -----------------------------------------------------------------------
    # Password reset (SPEC-identity R2)
    # -----------------------------------------------------------------------

    async def request_password_reset(self, email: str) -> None:
        """Email a reset link to an active user. Says nothing either way."""
        # Count every request, known address or not, so the limit can't be
        # used to probe.
        if await _over_hourly_limit(
            self.redis, "pwreset:addr:", email, RESET_EMAILS_PER_ADDRESS_PER_HOUR
        ):
            return

        user = await self.repo.get_by_email(email)
        if user is None or not user.is_active:
            return

        # Only the newest link works.
        await revoke_action_tokens(
            self.db, purpose=PASSWORD_RESET_PURPOSE, subject_id=user.id
        )
        token = issue_action_token(
            self.db,
            purpose=PASSWORD_RESET_PURPOSE,
            subject_id=user.id,
            email=user.email,
            expires_in=PASSWORD_RESET_TTL,
        )
        await notify(
            self.db,
            type=NotificationType.IDENTITY_PASSWORD_RESET,
            recipient=user,
            context={
                "name": user.full_name,
                "reset_url": f"{settings.public_web_url}/reset-password?token={token}",
            },
        )
        await self.db.commit()  # queues the email

    async def confirm_password_reset(self, token: str, new_password: str) -> None:
        """Set the password and sign the user out everywhere."""
        try:
            action = await redeem_action_token(
                self.db, token=token, purpose=PASSWORD_RESET_PURPOSE
            )
        except TokenInvalid:
            raise _invalid_link() from None

        user = await self.repo.get_by_id(action.subject_id)
        if user is None or not user.is_active:
            raise _invalid_link()

        user.hashed_password = await run_in_threadpool(hash_password, new_password)
        user.tokens_valid_after = datetime.now(UTC)
        # Redeeming the emailed link proves the user controls the address.
        user.is_verified = True
        await notify(
            self.db,
            type=NotificationType.IDENTITY_PASSWORD_CHANGED,
            recipient=user,
            context={"name": user.full_name},
        )
        await self.db.commit()

    # -----------------------------------------------------------------------
    # Email verification (SPEC-identity R3)
    # -----------------------------------------------------------------------

    async def _send_verification(self, user: User) -> None:
        """Revoke earlier links and add a new one with its email to the
        session; the caller commits, which queues the email."""
        await revoke_action_tokens(
            self.db, purpose=EMAIL_VERIFICATION_PURPOSE, subject_id=user.id
        )
        token = issue_action_token(
            self.db,
            purpose=EMAIL_VERIFICATION_PURPOSE,
            subject_id=user.id,
            email=user.email,
            expires_in=EMAIL_VERIFICATION_TTL,
        )
        await notify(
            self.db,
            type=NotificationType.IDENTITY_EMAIL_VERIFICATION,
            recipient=user,
            context={
                "name": user.full_name,
                "verify_url": f"{settings.public_web_url}/verify-email?token={token}",
            },
        )

    async def verify_email(self, token: str) -> None:
        try:
            action = await redeem_action_token(
                self.db, token=token, purpose=EMAIL_VERIFICATION_PURPOSE
            )
        except TokenInvalid:
            raise _invalid_link() from None

        user = await self.repo.get_by_id(action.subject_id)
        if user is None or not user.is_active:
            raise _invalid_link()
        user.is_verified = True
        await self.db.commit()

    async def resend_verification(self, user: User) -> None:
        """A new link for a signed-in, unverified user. Says nothing either
        way: a verified user or one past the hourly limit gets no email."""
        if user.is_verified:
            return
        if await _over_hourly_limit(
            self.redis, "verify:addr:", user.email, VERIFY_EMAILS_PER_ADDRESS_PER_HOUR
        ):
            return
        await self._send_verification(user)
        await self.db.commit()

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    async def _get_user_by_id_str(self, user_id_str: str) -> User | None:
        import uuid

        try:
            uid = uuid.UUID(user_id_str)
        except ValueError:
            return None
        return await self.repo.get_by_id(uid)
