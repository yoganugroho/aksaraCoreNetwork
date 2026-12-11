"""
The three seeded demo accounts and the sample journal (docs/design/demo-mode.md
§4). IDs are uuid5 over a fixed namespace, so seeding is a plain upsert,
landing paths are constants, and demo sessions survive the nightly reset.
No password lives here: visitors sign in only through POST /auth/demo/login.
"""

import uuid
from dataclasses import dataclass
from typing import Literal

_NAMESPACE = uuid.UUID("5d6c0b1e-4f0a-4c2e-9a57-0d3e7b2f9c41")

DemoRole = Literal["admin", "journal_manager", "user"]

DEMO_JOURNAL_ID = uuid.uuid5(_NAMESPACE, "journal:jos")
SAMPLE_JOURNAL_SHORT_NAME = "jos"


@dataclass(frozen=True)
class DemoAccount:
    role: DemoRole
    label: str
    full_name: str
    email: str
    landing_path: str

    @property
    def user_id(self) -> uuid.UUID:
        return uuid.uuid5(_NAMESPACE, f"user:{self.role}")


ACCOUNTS: dict[str, DemoAccount] = {
    a.role: a
    for a in (
        DemoAccount(
            "admin",
            "Site admin",
            "Demo Admin",
            "admin@demo.aksara.science",
            "/dashboard/journal-specs",
        ),
        DemoAccount(
            "journal_manager",
            "Journal manager",
            "Demo Journal Manager",
            "manager@demo.aksara.science",
            f"/dashboard/journals/{DEMO_JOURNAL_ID}/queue",
        ),
        DemoAccount(
            "user",
            "Author & reviewer",
            "Demo Researcher",
            "user@demo.aksara.science",
            "/dashboard",
        ),
    )
}

_EMAILS = frozenset(a.email for a in ACCOUNTS.values())


def is_demo_email(email: str) -> bool:
    return email.lower() in _EMAILS
