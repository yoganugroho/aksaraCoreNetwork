"""
The ORCID OAuth client (SPEC-identity R4): the authorize link and the
authorization-code exchange, scope /authenticate. Shapes follow ORCID's
"get an authenticated ORCID iD" tutorial: the token response carries the
researcher's `orcid` iD and `name`.

Errors never carry the client secret or ORCID's response body.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from app.core.config import settings

_ID = re.compile(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]")


@dataclass(frozen=True)
class OrcidIdentity:
    orcid_id: str
    name: str | None


class OrcidError(Exception):
    """The exchange failed; the message is safe to log."""


def valid_orcid_id(value: str) -> bool:
    """Format 0000-0000-0000-000X and the ISO 7064 mod 11-2 check digit."""
    if not _ID.fullmatch(value):
        return False
    digits = value.replace("-", "")
    total = 0
    for d in digits[:-1]:
        total = (total + int(d)) * 2
    check = (12 - total % 11) % 11
    return digits[-1] == ("X" if check == 10 else str(check))


def authorize_url(state: str) -> str:
    query = urlencode(
        {
            "client_id": settings.orcid_client_id,
            "response_type": "code",
            "scope": "/authenticate",
            "redirect_uri": settings.orcid_redirect_uri,
            "state": state,
        }
    )
    return f"{settings.orcid_base_url}/oauth/authorize?{query}"


async def exchange_code(
    code: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> OrcidIdentity:
    """Trade the callback's code for the researcher's iD and name."""
    try:
        async with httpx.AsyncClient(transport=transport, timeout=10.0) as client:
            resp = await client.post(
                f"{settings.orcid_base_url}/oauth/token",
                headers={"Accept": "application/json"},
                data={
                    "client_id": settings.orcid_client_id,
                    "client_secret": settings.orcid_client_secret,
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": settings.orcid_redirect_uri,
                },
            )
    except httpx.HTTPError as exc:
        raise OrcidError(f"ORCID token request failed: {type(exc).__name__}") from None

    if resp.status_code != 200:
        raise OrcidError(f"ORCID token request returned {resp.status_code}")
    try:
        body = resp.json()
    except ValueError:
        raise OrcidError("ORCID token response was not JSON") from None
    orcid_id = body.get("orcid") if isinstance(body, dict) else None
    if not isinstance(orcid_id, str) or not valid_orcid_id(orcid_id):
        raise OrcidError("ORCID token response had no valid iD")
    name = body.get("name")
    name = name.strip() if isinstance(name, str) else ""
    return OrcidIdentity(orcid_id=orcid_id, name=name or None)
