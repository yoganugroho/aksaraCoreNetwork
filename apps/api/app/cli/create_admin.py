"""
Create the first admin on a fresh install: a user account with the
platform-wide SUPER_ADMIN role, without going through the web sign-up.

    python -m app.cli.create_admin owner@example.org [--name "Full Name"]

In production, inside the API image (scripts/install.sh does this):

    docker compose ... run --rm api python -m app.cli.create_admin owner@example.org

The password is asked for twice, or read from ADMIN_PASSWORD when that is
set. If the email is already registered, the account keeps its password and
name and only gets the role (the same as app.cli.grant_admin).
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
from collections.abc import Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.grant_admin import grant_super_admin
from app.core.security import hash_password
from app.repositories.user_repository import UserRepository
from app.schemas.auth import RegisterRequest


async def create_admin(
    db: AsyncSession, email: str, full_name: str, get_password: Callable[[], str]
) -> bool:
    """
    Make email a SUPER_ADMIN, creating the account if needed. Returns True
    if the account was created. get_password is only called for a new
    account; the sign-up rules apply to it (ValueError if they fail).
    """
    repo = UserRepository(db)
    created = await repo.get_by_email(email) is None
    if created:
        payload = RegisterRequest(
            email=email, password=get_password(), full_name=full_name
        )
        await repo.create(
            email=payload.email,
            hashed_password=hash_password(payload.password),
            full_name=payload.full_name,
        )
    await grant_super_admin(db, email)  # commits the new account with the role
    return created


def _ask_password() -> str:
    from_env = os.environ.get("ADMIN_PASSWORD")
    if from_env:
        return from_env
    password = getpass.getpass(
        "Admin password (8+ characters, a capital and a digit): "
    )
    if getpass.getpass("Repeat the password: ") != password:
        raise ValueError("The passwords don't match.")
    return password


async def _run(email: str, full_name: str) -> bool:
    from app.core.database import _get_engine

    engine, session_factory = _get_engine()
    try:
        async with session_factory() as db:
            return await create_admin(db, email, full_name, _ask_password)
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create the first admin account (SUPER_ADMIN)."
    )
    parser.add_argument("email")
    parser.add_argument(
        "--name", default="Administrator", help="full name shown in the app"
    )
    args = parser.parse_args(argv)

    try:
        created = asyncio.run(_run(args.email, args.name))
    except ValueError as exc:
        # pydantic's ValidationError is a ValueError: bad email or weak password
        print(f"Admin not created: {exc}", file=sys.stderr)
        return 1
    if created:
        print(f"Created admin {args.email}.")
    else:
        print(
            f"{args.email} was already registered: password unchanged, SUPER_ADMIN granted."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
