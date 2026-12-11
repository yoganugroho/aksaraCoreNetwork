"""
Link an ORCID iD to a signed-in account (SPEC-identity R4), behind
feature_orcid_auth. ORCID is not a way to sign in: people sign in with email
and password, then link their iD from their profile settings.

    GET    /auth/orcid/enabled   {"enabled": bool}; always answers, for the web app
    GET    /auth/orcid/login     signed in: store a one-time state, redirect to ORCID
    GET    /auth/orcid/callback  check the state, then the code; link the iD
    DELETE /auth/orcid           unlink the signed-in user's iD

The callback checks `state` (query == cookie, and present in Redis, taken
with GETDEL so it works once) before it reads `code`. Every failure redirects
to /dashboard/settings?orcid=failed with nothing changed. Logs say what
happened, never the iD, name, code or state.
"""

import json
import logging
import secrets

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import CurrentUser, get_current_user, get_redis, limiter
from app.identity import orcid
from app.models.user import User
from app.repositories.user_repository import UserRepository

logger = logging.getLogger(__name__)

STATE_COOKIE = "orcid_state"
TTL = 600  # seconds, for the state


def _enabled() -> None:
    if not settings.feature_orcid_auth:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)


router = APIRouter(prefix="/auth/orcid", tags=["auth"])


def _redirect(path: str) -> RedirectResponse:
    response = RedirectResponse(
        f"{settings.public_web_url}{path}", status_code=status.HTTP_302_FOUND
    )
    response.delete_cookie(STATE_COOKIE, path="/auth/orcid")
    return response


async def _signed_in(request: Request, db, redis) -> User | None:
    """The user the access cookie belongs to, with get_current_user's checks;
    None instead of 401, since these routes answer with redirects."""
    try:
        return await get_current_user(
            access_token=request.cookies.get("access_token"), db=db, redis=redis
        )
    except HTTPException:
        return None


FAILED = "/dashboard/settings?orcid=failed"


def _failed(outcome: str) -> RedirectResponse:
    logger.info("orcid.callback.%s", outcome)
    return _redirect(FAILED)


@router.get("/enabled", summary="Whether ORCID linking is turned on")
async def enabled() -> dict:
    return {"enabled": settings.feature_orcid_auth}


@router.get(
    "/login",
    dependencies=[Depends(_enabled)],
    summary="Start linking an ORCID iD (redirects to ORCID)",
)
@limiter.limit("10/minute")  # each call stores a state for 10 minutes
async def login(
    request: Request,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> RedirectResponse:
    user = await _signed_in(request, db, redis)
    if user is None:
        return _failed("link_signed_out")
    data = {"user_id": str(user.id)}
    state = secrets.token_urlsafe(32)
    await redis.set(f"orcid:state:{state}", json.dumps(data), ex=TTL, nx=True)
    response = RedirectResponse(
        orcid.authorize_url(state), status_code=status.HTTP_302_FOUND
    )
    response.set_cookie(
        STATE_COOKIE,
        state,
        max_age=TTL,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",  # sent on the top-level redirect back from ORCID
        path="/auth/orcid",
    )
    return response


@router.get(
    "/callback",
    dependencies=[Depends(_enabled)],
    summary="Where ORCID sends the user back",
)
async def callback(
    request: Request,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> RedirectResponse:
    params = request.query_params
    state = params.get("state") or ""
    cookie = request.cookies.get(STATE_COOKIE) or ""
    if not state or not cookie or not secrets.compare_digest(state, cookie):
        return _failed("state_mismatch")
    stored = await redis.getdel(f"orcid:state:{state}")
    if stored is None:
        return _failed("state_unknown")
    if params.get("error"):
        return _failed("orcid_error")
    code = params.get("code")
    if not code:
        return _failed("no_code")
    data = json.loads(stored)
    # The user who started the link must still be the one signed in.
    linking = await _signed_in(request, db, redis)
    if linking is None or str(linking.id) != data.get("user_id"):
        return _failed("link_other_user")

    try:
        identity = await orcid.exchange_code(code)
    except orcid.OrcidError as exc:
        logger.warning("orcid.callback.exchange_failed: %s", exc)
        return _redirect(FAILED)

    holder = await UserRepository(db).get_by_orcid(identity.orcid_id)
    return await _link(db, linking, holder=holder, orcid_id=identity.orcid_id)


async def _link(db: AsyncSession, user: User, holder: User | None, orcid_id: str):
    taken = "/dashboard/settings?orcid=taken"
    if holder is not None and holder.id != user.id:
        logger.info("orcid.link.taken")
        return _redirect(taken)
    user.orcid_id = orcid_id
    try:
        await db.commit()
    except IntegrityError:  # another account linked it since the lookup
        await db.rollback()
        logger.info("orcid.link.taken")
        return _redirect(taken)
    logger.info("orcid.link.linked")
    return _redirect("/dashboard/settings?orcid=linked")


@router.delete(
    "",
    dependencies=[Depends(_enabled)],
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Unlink your ORCID iD",
)
async def unlink(
    current_user: CurrentUser, db: AsyncSession = Depends(get_db)
) -> Response:
    current_user.orcid_id = None
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
