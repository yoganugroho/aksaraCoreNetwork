"""
Demo-mode guards (docs/design/demo-mode.md §5.3). One click makes anyone a
platform admin on the demo, so these protect what would break the demo for
every other visitor. Each is a no-op unless feature_demo_mode is on.
"""

import uuid

from fastapi import HTTPException

from app.core.config import settings
from app.demo.accounts import ACCOUNTS, DEMO_JOURNAL_ID
from app.submissions.service import problem

_DEMO_USER_IDS = frozenset(a.user_id for a in ACCOUNTS.values())


def is_demo_journal(journal_id: uuid.UUID) -> bool:
    return settings.feature_demo_mode and journal_id == DEMO_JOURNAL_ID


def is_demo_user(user_id: uuid.UUID) -> bool:
    return settings.feature_demo_mode and user_id in _DEMO_USER_IDS


def demo_protected(detail: str) -> HTTPException:
    return problem(403, "demo-protected", "Protected in the Demo", detail)


def demo_byok_disabled() -> HTTPException:
    # Every visitor shares the demo accounts, so a saved key would be used by
    # everyone until the nightly reset.
    return problem(
        403,
        "demo-byok-disabled",
        "API Keys Are Off in the Demo",
        "Demo accounts are shared, so API keys can't be saved here.",
    )
