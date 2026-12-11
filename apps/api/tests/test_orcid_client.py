"""
The ORCID client (SPEC-identity R4; task I5): the authorize link, the code
exchange against a stubbed transport, and the iD check. No DB, no network.
Request and response shapes follow ORCID's "get an authenticated ORCID iD"
tutorial; Checkpoint I-2 confirms them against the sandbox.
"""

import logging
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.core.config import settings
from app.identity import orcid

SECRET = "orcid-secret-DO-NOT-LEAK"


@pytest.fixture(autouse=True)
def orcid_settings(monkeypatch):
    monkeypatch.setattr(settings, "orcid_client_id", "APP-TEST123")
    monkeypatch.setattr(settings, "orcid_client_secret", SECRET)
    monkeypatch.setattr(
        settings, "orcid_redirect_uri", "http://localhost:8000/auth/orcid/callback"
    )
    monkeypatch.setattr(settings, "orcid_base_url", "https://sandbox.orcid.org")


def _transport(status=200, body=None, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)

    return httpx.MockTransport(handler)


TOKEN_RESPONSE = {
    "access_token": "a",
    "token_type": "bearer",
    "refresh_token": "r",
    "expires_in": 631138518,
    "scope": "/authenticate",
    "name": "Sofia Garcia",
    "orcid": "0000-0002-1825-0097",
}


# ── The iD check ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "value",
    ["0000-0002-1825-0097", "0000-0001-5109-3700", "0000-0002-1694-233X"],
)
def test_valid_ids(value):
    assert orcid.valid_orcid_id(value)


@pytest.mark.parametrize(
    "value",
    [
        "0000-0002-1825-0098",  # wrong check digit
        "0000000218250097",  # no hyphens
        "0000-0002-1825-009",  # too short
        "https://orcid.org/0000-0002-1825-0097",  # a URL, not an iD
        "0000-0002-1694-233x",  # lowercase X
        "",
    ],
)
def test_invalid_ids(value):
    assert not orcid.valid_orcid_id(value)


# ── The authorize link ────────────────────────────────────────────────────


def test_authorize_url():
    url = urlsplit(orcid.authorize_url("st4te"))
    assert (url.scheme, url.netloc, url.path) == (
        "https",
        "sandbox.orcid.org",
        "/oauth/authorize",
    )
    assert parse_qs(url.query) == {
        "client_id": ["APP-TEST123"],
        "response_type": ["code"],
        "scope": ["/authenticate"],
        "redirect_uri": ["http://localhost:8000/auth/orcid/callback"],
        "state": ["st4te"],
    }
    assert SECRET not in orcid.authorize_url("st4te")


# ── The code exchange ─────────────────────────────────────────────────────


async def test_exchange_sends_the_form_orcid_expects():
    seen = []
    identity = await orcid.exchange_code(
        "Q70Y3A", transport=_transport(body=TOKEN_RESPONSE, seen=seen)
    )

    assert identity == orcid.OrcidIdentity("0000-0002-1825-0097", "Sofia Garcia")
    (req,) = seen
    assert (req.method, str(req.url)) == (
        "POST",
        "https://sandbox.orcid.org/oauth/token",
    )
    assert req.headers["accept"] == "application/json"
    assert req.headers["content-type"] == "application/x-www-form-urlencoded"
    assert parse_qs(req.content.decode()) == {
        "client_id": ["APP-TEST123"],
        "client_secret": [SECRET],
        "grant_type": ["authorization_code"],
        "code": ["Q70Y3A"],
        "redirect_uri": ["http://localhost:8000/auth/orcid/callback"],
    }


async def test_an_empty_name_is_none():
    body = dict(TOKEN_RESPONSE, name="  ")
    identity = await orcid.exchange_code("c", transport=_transport(body=body))
    assert identity.name is None


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (400, {"error": "invalid_grant", "error_description": "Reused code"}),
        (500, "upstream broke"),
        (200, "not json"),
        (200, dict(TOKEN_RESPONSE, orcid="0000-0002-1825-0098")),  # bad check digit
        (200, {k: v for k, v in TOKEN_RESPONSE.items() if k != "orcid"}),
    ],
)
async def test_a_failed_exchange_raises_without_the_secret(status, body, caplog):
    caplog.set_level(logging.DEBUG)
    with pytest.raises(orcid.OrcidError) as failed:
        await orcid.exchange_code("c", transport=_transport(status, body))
    assert SECRET not in str(failed.value)
    assert "upstream broke" not in str(failed.value)  # never the provider's body
    assert all(SECRET not in r.getMessage() for r in caplog.records)


async def test_a_network_error_is_an_orcid_error():
    def boom(request):
        raise httpx.ConnectError("down")

    with pytest.raises(orcid.OrcidError):
        await orcid.exchange_code("c", transport=httpx.MockTransport(boom))


def test_production_base_url_is_used_when_set(monkeypatch):
    monkeypatch.setattr(settings, "orcid_base_url", "https://orcid.org")
    assert orcid.authorize_url("s").startswith("https://orcid.org/oauth/authorize?")


def test_settings_default_to_the_sandbox():
    from app.core.config import Settings

    assert Settings().orcid_base_url == "https://sandbox.orcid.org"
