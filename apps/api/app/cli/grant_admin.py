"""
Grant (or revoke) the platform-wide SUPER_ADMIN role.

Journal create/update/delete require SUPER_ADMIN, and nothing in the app
grants it, so the first admin is bootstrapped from the command line:

    make grant-admin EMAIL=editor@example.org
    python -m app.cli.grant_admin editor@example.org [--revoke]

In production, inside the API container:

    docker exec aksara_api python -m app.cli.grant_admin editor@example.org

The user must already have registered. The role is stored as a
journal_memberships row with journal_id NULL (platform-wide), which is
what require_platform_role and GET /auth/me read.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.events import Actor, emit
from app.events.journal_access import PLATFORM_ADMIN_GRANTED, PLATFORM_ADMIN_REVOKED
from app.models.journal_membership import JournalMembership, RoleEnum
from app.repositories.user_repository import UserRepository


class UserNotFoundError(LookupError):
    """No registered user has this email."""


def _platform_admin_filter(user_id):
    return (
        JournalMembership.user_id == user_id,
        JournalMembership.role == RoleEnum.SUPER_ADMIN,
        JournalMembership.journal_id.is_(None),
    )


async def grant_super_admin(db: AsyncSession, email: str) -> bool:
    """Grant SUPER_ADMIN. Returns False if the user already had it."""
    user = await UserRepository(db).get_by_email(email)
    if user is None:
        raise UserNotFoundError(email)

    existing = await db.execute(
        select(JournalMembership.id).where(*_platform_admin_filter(user.id))
    )
    if existing.scalar_one_or_none() is not None:
        return False

    db.add(
        JournalMembership(user_id=user.id, journal_id=None, role=RoleEnum.SUPER_ADMIN)
    )
    # Run from the command line, so no user is the actor.
    emit(db, PLATFORM_ADMIN_GRANTED, actor=Actor.system(), payload={"user_id": user.id})
    await db.commit()
    return True


async def revoke_super_admin(db: AsyncSession, email: str) -> bool:
    """Revoke SUPER_ADMIN. Returns False if the user did not have it."""
    user = await UserRepository(db).get_by_email(email)
    if user is None:
        raise UserNotFoundError(email)

    result = await db.execute(
        delete(JournalMembership).where(*_platform_admin_filter(user.id))
    )
    revoked = result.rowcount > 0
    if revoked:
        emit(
            db,
            PLATFORM_ADMIN_REVOKED,
            actor=Actor.system(),
            payload={"user_id": user.id},
        )
    await db.commit()
    return revoked


async def _run(email: str, revoke: bool) -> str:
    from app.core.database import _get_engine

    engine, session_factory = _get_engine()
    try:
        async with session_factory() as db:
            if revoke:
                changed = await revoke_super_admin(db, email)
                return (
                    f"Revoked SUPER_ADMIN from {email}."
                    if changed
                    else f"{email} was not a SUPER_ADMIN."
                )
            changed = await grant_super_admin(db, email)
            return (
                f"Granted SUPER_ADMIN to {email}."
                if changed
                else f"{email} is already a SUPER_ADMIN."
            )
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Grant or revoke the platform SUPER_ADMIN role."
    )
    parser.add_argument("email", help="email of an already-registered user")
    parser.add_argument("--revoke", action="store_true", help="remove the role instead")
    args = parser.parse_args(argv)

    try:
        print(asyncio.run(_run(args.email, args.revoke)))
    except UserNotFoundError:
        print(
            f"No registered user with email {args.email}. Register first, then retry.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
