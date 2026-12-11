"""
One-click demo sign-in (docs/design/demo-mode.md §5.2), behind
feature_demo_mode. Public demo instances only.

    GET  /auth/demo        always answers: whether demo mode is on, and the
                           demo accounts (metadata only, never a password)
    POST /auth/demo/login  {"role": ...}: end the caller's current session,
                           then sign in as that seeded demo account
"""

from typing import Annotated

import redis.asyncio as aioredis
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_redis, limiter
from app.demo.accounts import ACCOUNTS, SAMPLE_JOURNAL_SHORT_NAME, DemoRole
from app.repositories.user_repository import UserRepository
from app.routers.auth import _set_auth_cookies
from app.services.auth_service import AuthService
from app.submissions.service import problem


def _enabled() -> None:
    if not settings.feature_demo_mode:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)


router = APIRouter(prefix="/auth/demo", tags=["auth"])


class DemoLoginRequest(BaseModel):
    role: DemoRole


@router.get("", summary="Whether demo mode is on, and its demo accounts")
async def demo_status() -> dict:
    if not settings.feature_demo_mode:
        return {
            "enabled": False,
            "sample_journal_short_name": None,
            "resets_daily": False,
            "accounts": [],
        }
    return {
        "enabled": True,
        "sample_journal_short_name": SAMPLE_JOURNAL_SHORT_NAME,
        "resets_daily": settings.demo_auto_reset,
        "accounts": [
            {
                "role": a.role,
                "label": a.label,
                "email": a.email,
                "landing_path": a.landing_path,
            }
            for a in ACCOUNTS.values()
        ],
    }


@router.post(
    "/login",
    dependencies=[Depends(_enabled)],
    summary="Sign in as a seeded demo account",
)
@limiter.limit("20/minute")
async def demo_login(
    request: Request,
    body: DemoLoginRequest,
    response: Response,
    access_token: Annotated[str | None, Cookie(alias="access_token")] = None,
    refresh_token: Annotated[str | None, Cookie(alias="refresh_token")] = None,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> dict:
    account = ACCOUNTS[body.role]
    user = await UserRepository(db).get_by_id(account.user_id)
    if user is None or not user.is_active:
        raise problem(
            503, "demo-not-seeded", "Demo Not Seeded", "Demo accounts are not seeded."
        )
    service = AuthService(db, redis)
    # Switching roles leaves no session behind (the refresh cookie's path is
    # /auth, so it arrives here too).
    await service.logout(access_token, refresh_token)
    _set_auth_cookies(response, service.issue_tokens(user))
    return {"role": account.role, "landing_path": account.landing_path}
