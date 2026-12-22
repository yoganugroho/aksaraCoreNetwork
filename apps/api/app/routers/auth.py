"""
Auth Router — POST /auth/register, login, refresh, logout, GET /auth/me
JWT tokens are set and read via httpOnly cookies (not Authorization header).
"""

import logging
from typing import Annotated

import redis.asyncio as aioredis
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import CurrentUser, get_platform_roles, get_redis, limiter
from app.core.security import verify_password
from app.identity import account
from app.models.language_pack import LanguagePack
from app.repositories.membership_repository import MembershipRepository
from app.schemas.auth import (
    DeleteAccountRequest,
    LoginRequest,
    MessageResponse,
    PasswordResetConfirm,
    PasswordResetRequest,
    RegisterRequest,
    TokenResponse,
    VerifyEmailRequest,
)
from app.schemas.user import MembershipSummary, UserMe, UserRead
from app.services.auth_service import AuthService
from app.services.storage_service import StorageService
from app.submissions.service import problem

router = APIRouter()
logger = logging.getLogger(__name__)

# The refresh cookie must reach both /auth/refresh and /auth/logout, or
# logout cannot revoke it. Older sessions still hold a cookie scoped to the
# legacy path; logout clears that one too.
REFRESH_COOKIE_PATH = "/auth"
LEGACY_REFRESH_COOKIE_PATH = "/auth/refresh"


def _set_auth_cookies(response: Response, tokens: TokenResponse) -> None:
    """Set access and refresh tokens as httpOnly cookies."""
    response.set_cookie(
        key="access_token",
        value=tokens.access_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
    )
    response.set_cookie(
        key="refresh_token",
        value=tokens.refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.refresh_token_expire_days * 86400,
        path=REFRESH_COOKIE_PATH,
    )


@router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user",
)
@limiter.limit("5/minute")
async def register(
    request: Request,
    payload: RegisterRequest,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> UserRead:
    # Off on a public demo: with email off, a new account could never verify.
    if settings.feature_demo_mode:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return await AuthService(db, redis).register(payload)


@router.post(
    "/login",
    response_model=MessageResponse,
    summary="Login and receive JWT tokens via httpOnly cookies",
)
@limiter.limit("5/minute")
async def login(
    request: Request,
    payload: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> MessageResponse:
    service = AuthService(db, redis)
    tokens = await service.login(payload)
    _set_auth_cookies(response, tokens)
    return MessageResponse(message="Login successful")


@router.post(
    "/password-reset/request",
    response_model=MessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Email a password reset link (same response whether or not the email exists)",
)
@limiter.limit("5/minute")
async def request_password_reset(
    request: Request,
    payload: PasswordResetRequest,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> MessageResponse:
    await AuthService(db, redis).request_password_reset(payload.email)
    return MessageResponse(
        message="If an account exists for that email, we've sent a link to reset the password."
    )


@router.post(
    "/password-reset/confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Set a new password with a reset link; signs out every session",
)
@limiter.limit("5/minute")
async def confirm_password_reset(
    request: Request,
    payload: PasswordResetConfirm,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> None:
    await AuthService(db, redis).confirm_password_reset(
        payload.token, payload.new_password
    )


@router.post(
    "/verify-email",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Confirm the account's email with the emailed link",
)
@limiter.limit("5/minute")
async def verify_email(
    request: Request,
    payload: VerifyEmailRequest,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> None:
    await AuthService(db, redis).verify_email(payload.token)


@router.post(
    "/verify-email/resend",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Email a new verification link (nothing is sent if already verified)",
)
@limiter.limit("5/minute")
async def resend_verification(
    request: Request,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> None:
    await AuthService(db, redis).resend_verification(current_user)


@router.post(
    "/refresh",
    response_model=MessageResponse,
    summary="Rotate JWT tokens using refresh token cookie",
)
@limiter.limit("30/minute")
async def refresh(
    request: Request,
    response: Response,
    refresh_token: Annotated[str | None, Cookie(alias="refresh_token")] = None,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> MessageResponse:
    if not refresh_token:
        raise problem(
            401,
            "missing-token",
            "Missing Refresh Token",
            "No refresh token cookie found.",
        )
    service = AuthService(db, redis)
    tokens = await service.refresh(refresh_token)
    _set_auth_cookies(response, tokens)
    return MessageResponse(message="Token refreshed")


@router.post(
    "/logout",
    response_model=MessageResponse,
    summary="Logout — blacklist tokens and clear cookies",
)
async def logout(
    response: Response,
    access_token: Annotated[str | None, Cookie(alias="access_token")] = None,
    refresh_token: Annotated[str | None, Cookie(alias="refresh_token")] = None,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> MessageResponse:
    if access_token or refresh_token:
        service = AuthService(db, redis)
        await service.logout(access_token, refresh_token)

    # Clear cookies
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("refresh_token", path=REFRESH_COOKIE_PATH)
    response.delete_cookie("refresh_token", path=LEGACY_REFRESH_COOKIE_PATH)
    return MessageResponse(message="Logged out successfully")


@router.get(
    "/me",
    response_model=UserMe,
    summary="Get current authenticated user profile",
)
async def me(
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> UserMe:
    roles = await get_platform_roles(db, current_user.id)
    memberships = [
        MembershipSummary(
            journal_id=m.journal_id,
            journal_name=m.journal.name,
            journal_short_name=m.journal.short_name,
            role=m.role,
        )
        for m in await MembershipRepository(db).list_for_user(current_user.id)
    ]
    # Built field by field: UserMe.memberships shares its name with the
    # User.memberships relationship, which can't be lazy-loaded in async.
    profile = {
        name: getattr(current_user, name)
        for name in UserMe.model_fields
        if name not in ("roles", "memberships")
    }
    return UserMe(
        **profile,
        roles=sorted(roles, key=lambda r: r.value),
        memberships=memberships,
    )


# ── Download my data, delete my account (SPEC-identity R5) ───────────────


@router.get("/me/export", summary="Download my data as JSON")
async def export_my_data(
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> JSONResponse:
    """One export per user per hour (R5)."""
    if not await redis.set(f"export:user:{current_user.id}", 1, nx=True, ex=3600):
        raise problem(
            429,
            "export-limit",
            "Too Many Exports",
            "You can download your data once an hour. Try again later.",
        )
    data = await account.export_data(db, current_user)
    return JSONResponse(
        data,
        headers={"Content-Disposition": 'attachment; filename="aksara-my-data.json"'},
    )


@router.delete(
    "/me",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete my account (confirmed with the password)",
)
@limiter.limit("5/minute")
async def delete_my_account(
    request: Request,
    body: DeleteAccountRequest,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> Response:
    if not await run_in_threadpool(
        verify_password, body.password, current_user.hashed_password
    ):
        raise problem(
            403, "wrong-password", "Wrong Password", "The password is incorrect."
        )
    keys = await account.delete_account(db, current_user)
    await db.commit()
    # Only once the rows are gone, so a failed commit loses no file. The
    # account is deleted either way; a file storage misses is only logged.
    if keys:
        storage = StorageService()
        for key in keys:
            try:
                await run_in_threadpool(storage.delete_file, key)
            except Exception:
                logger.warning("Could not delete stored file %s", key)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("refresh_token", path=REFRESH_COOKIE_PATH)
    response.delete_cookie("refresh_token", path=LEGACY_REFRESH_COOKIE_PATH)
    return response


# ── The interface language (tasks/web-i18n L4) ───────────────────────────


class UiLanguage(BaseModel):
    ui_language: str | None = Field(None, max_length=35)


@router.put(
    "/me/ui-language",
    response_model=UiLanguage,
    summary="Choose the interface language",
)
async def set_ui_language(
    body: UiLanguage,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> UiLanguage:
    """English (None or "en") or an installed language pack's locale."""
    locale = body.ui_language if body.ui_language not in (None, "", "en") else None
    if locale is not None and await db.get(LanguagePack, locale) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "type": "https://aksara.science/errors/validation",
                "title": "Invalid Request",
                "status": 422,
                "detail": f"No language pack {locale!r} is installed",
                "errors": [
                    {"field": "ui_language", "message": "Not an installed language"}
                ],
            },
        )
    current_user.ui_language = locale
    db.add(current_user)
    await db.commit()
    return UiLanguage(ui_language=locale)
