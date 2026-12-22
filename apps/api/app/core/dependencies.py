"""
FastAPI dependencies — authentication and RBAC enforcement.
Protected routes use get_current_user(), require_platform_role() or
require_journal_role() as dependencies.
"""

import uuid
import warnings
from dataclasses import dataclass
from typing import Annotated

import redis.asyncio as aioredis
from fastapi import Cookie, Depends, HTTPException, status
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import JWTError, decode_access_token, issued_before
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.submissions.service import problem

limiter = Limiter(key_func=get_remote_address)

# Public pages are rendered by the web server, so every visitor's reads arrive
# from its one address: this limit is for the whole site, not one reader.
SITE_READS = "600/minute"

# ---------------------------------------------------------------------------
# Redis client (token blacklist)
# ---------------------------------------------------------------------------

_redis_pool: aioredis.Redis | None = None


async def get_redis() -> aioredis.Redis:
    global _redis_pool
    if _redis_pool is None:
        _redis_pool = aioredis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
    return _redis_pool


# ---------------------------------------------------------------------------
# Current User Dependency
# ---------------------------------------------------------------------------


async def get_current_user(
    access_token: Annotated[str | None, Cookie(alias="access_token")] = None,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> User:
    """
    Extract and validate the current user from the httpOnly access_token cookie.
    Raises 401 if missing, invalid, expired, or blacklisted.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={
            "type": "https://aksara.science/errors/unauthorized",
            "title": "Unauthorized",
            "status": 401,
            "detail": "Could not validate credentials",
        },
        headers={"WWW-Authenticate": "Bearer"},
    )

    if not access_token:
        raise credentials_exception

    try:
        user_id_str = decode_access_token(access_token)
        user_id = uuid.UUID(user_id_str)
    except (JWTError, ValueError):
        raise credentials_exception

    # Check if token is blacklisted
    is_blacklisted = await redis.get(f"blacklist:access:{access_token}")
    if is_blacklisted:
        raise credentials_exception

    repo = UserRepository(db)
    user = await repo.get_by_id(user_id)

    if user is None or issued_before(access_token, user.tokens_valid_after):
        raise credentials_exception
    if not user.is_active:
        raise problem(403, "inactive", "Account Inactive", "User account is inactive")

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def require_verified_email(current_user: CurrentUser) -> User:
    """
    The signed-in user, if their email is confirmed (SPEC-identity R3).
    For actions that need a confirmed address: submitting to a journal
    (submissions, M1-8) and accepting a reviewer role (peer-review).
    """
    if not current_user.is_verified:
        raise problem(
            403,
            "email-not-verified",
            "Email Not Verified",
            "Confirm your email address first. "
            "We sent you a link when you registered.",
        )
    return current_user


# ---------------------------------------------------------------------------
# RBAC — Role-Based Access Control
#
# Platform roles live in journal_memberships rows with journal_id NULL (only
# SUPER_ADMIN, enforced by a CHECK constraint); every other role belongs to
# one journal. Roles are not inherited: each guard lists every role it
# accepts. Who may grant which staff role is in app.core.permissions.
# ---------------------------------------------------------------------------


def _forbidden(roles) -> HTTPException:
    return problem(
        403,
        "forbidden",
        "Forbidden",
        "You don't have permission to do this. "
        f"Required role: {', '.join(r.value for r in roles)}.",
    )


async def get_platform_roles(db: AsyncSession, user_id: uuid.UUID) -> set[RoleEnum]:
    """
    Platform-wide roles of a user (journal_id NULL).

    Queried explicitly: lazy-loading user.memberships in an async session
    raises MissingGreenlet.
    """
    result = await db.execute(
        select(JournalMembership.role).where(
            JournalMembership.user_id == user_id,
            JournalMembership.journal_id.is_(None),
        )
    )
    return set(result.scalars().all())


async def _platform_and_journal_roles(
    db: AsyncSession, user_id: uuid.UUID, journal_id: uuid.UUID
) -> tuple[set[RoleEnum], set[RoleEnum]]:
    """Platform roles and roles in journal_id, in one query."""
    result = await db.execute(
        select(JournalMembership.journal_id, JournalMembership.role).where(
            JournalMembership.user_id == user_id,
            (JournalMembership.journal_id == journal_id)
            | JournalMembership.journal_id.is_(None),
        )
    )
    platform: set[RoleEnum] = set()
    journal: set[RoleEnum] = set()
    for row_journal_id, role in result.all():
        if row_journal_id is None:
            platform.add(role)
        elif row_journal_id == journal_id:
            journal.add(role)
    return platform, journal


async def get_journal_roles(
    db: AsyncSession, user_id: uuid.UUID, journal_id: uuid.UUID
) -> set[RoleEnum]:
    """Roles a user holds in one journal (platform roles not included)."""
    _, journal = await _platform_and_journal_roles(db, user_id, journal_id)
    return journal


def require_platform_role(*roles: RoleEnum):
    """
    Dependency factory for platform-wide roles. Journal-scoped rows never
    count, so a journal manager can't pass a platform check.

    Usage:
        @router.get("/admin", dependencies=[Depends(require_platform_role(RoleEnum.SUPER_ADMIN))])
    """

    async def _check_roles(
        current_user: CurrentUser,
        db: AsyncSession = Depends(get_db),
    ) -> User:
        if not (await get_platform_roles(db, current_user.id)).intersection(roles):
            raise _forbidden(roles)
        return current_user

    return _check_roles


def require_roles(*roles: RoleEnum):
    """Deprecated alias of require_platform_role; removed in journal-setup."""
    warnings.warn(
        "require_roles is deprecated; use require_platform_role or require_journal_role",
        DeprecationWarning,
        stacklevel=2,
    )
    return require_platform_role(*roles)


@dataclass(frozen=True)
class JournalAccess:
    """What require_journal_role found: the journal and the caller's place in it."""

    user: User
    journal: Journal
    roles: frozenset[RoleEnum]  # roles in this journal only
    is_platform_admin: bool


def require_journal_role(*roles: RoleEnum):
    """
    Dependency factory for journal-scoped routes. Reads journal_id from the
    path. 404 if the journal doesn't exist; SUPER_ADMIN always passes;
    otherwise the caller needs one of roles in this journal.

    Usage:
        Manager = Annotated[JournalAccess, Depends(require_journal_role(RoleEnum.JOURNAL_MANAGER))]
    """

    async def _check_journal_role(
        journal_id: uuid.UUID,
        current_user: CurrentUser,
        db: AsyncSession = Depends(get_db),
    ) -> JournalAccess:
        journal = await db.get(Journal, journal_id)
        if journal is None:
            raise problem(404, "not-found", "Not Found", "Journal not found")
        platform, journal_roles = await _platform_and_journal_roles(
            db, current_user.id, journal_id
        )
        is_admin = RoleEnum.SUPER_ADMIN in platform
        if not is_admin and not journal_roles.intersection(roles):
            raise _forbidden(roles)
        return JournalAccess(
            user=current_user,
            journal=journal,
            roles=frozenset(journal_roles),
            is_platform_admin=is_admin,
        )

    return _check_journal_role
