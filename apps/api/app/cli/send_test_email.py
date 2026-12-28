"""
Send system.test_email to an address and print the delivery result.

    cd apps/api && .venv/bin/python -m app.cli.send_test_email you@example.org

In production, inside the API container:

    docker exec aksara_api python -m app.cli.send_test_email you@example.org

The email goes through notify() and the Celery worker like any other, so a
worker must be listening on the `notifications` queue. Exit code 0 means SENT.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.notification import EmailStatus, Notification
from app.notifications.types import NotificationType
from app.repositories.user_repository import UserRepository
from app.services.notification_service import notify

DEFAULT_TIMEOUT = 30.0


async def send_test_email(
    sessions: async_sessionmaker[AsyncSession],
    email: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    poll: float = 0.25,
) -> tuple[EmailStatus, str | None]:
    """Notify, commit, then wait up to `timeout` s for a final status."""
    async with sessions() as db:
        user = await UserRepository(db).get_by_email(email)
        n = await notify(
            db,
            type=NotificationType.SYSTEM_TEST_EMAIL,
            recipient=user or email,
            context={"name": user.full_name if user else email},
        )
        await db.commit()  # queues the email
        nid = n.id

    deadline = time.monotonic() + timeout
    while True:
        async with sessions() as db:
            row = await db.get(Notification, nid)
        assert row is not None
        if row.email_status != EmailStatus.PENDING or time.monotonic() >= deadline:
            return row.email_status, row.email_last_error
        await asyncio.sleep(poll)


async def _run(email: str, timeout: float) -> tuple[EmailStatus, str | None]:
    from app.core.database import _get_engine

    engine, sessions = _get_engine()
    try:
        return await send_test_email(sessions, email, timeout=timeout)
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Send a test email and print the result."
    )
    parser.add_argument("email", help="address to send to")
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=f"seconds to wait for the worker (default {DEFAULT_TIMEOUT:.0f})",
    )
    args = parser.parse_args(argv)

    status, error = asyncio.run(_run(args.email, args.timeout))
    if status == EmailStatus.SENT:
        print(f"SENT to {args.email}")
        return 0
    if status == EmailStatus.SKIPPED:
        print(
            "SKIPPED: SMTP is not configured "
            "(save it under Settings, or set SMTP_HOST and MAIL_FROM)"
        )
    elif status == EmailStatus.FAILED:
        print(f"FAILED: {error}")
    else:
        print(
            f"Still PENDING after {args.timeout:.0f}s. Is a worker listening on the "
            "notifications queue? (make dev-worker)"
        )
    return 1


if __name__ == "__main__":
    sys.exit(main())
