"""
Rate limits must be per client behind Traefik. uvicorn only rewrites the
client address from X-Forwarded-For for proxies listed in
--forwarded-allow-ips; without it every request appears to come from
Traefik and all users share one bucket. No Docker: the Dockerfile is parsed
and the app runs in-process behind uvicorn's proxy-headers middleware.
"""
import asyncio
import json
import re
import shlex
from pathlib import Path

import httpx
import pytest
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.core.dependencies import limiter
from app.main import create_app

DOCKERFILE = Path(__file__).resolve().parents[1] / "Dockerfile"
TRAEFIK = "172.18.0.2"


def _dockerfile_cmd() -> list[str]:
    line = next(l for l in DOCKERFILE.read_text().splitlines() if l.startswith("CMD "))
    argv = json.loads(line[4:])
    return shlex.split(argv[2]) if argv[:2] == ["sh", "-c"] else argv


def _forwarded_allow_ips() -> str:
    match = re.search(r'^ENV FORWARDED_ALLOW_IPS="([^"]+)"', DOCKERFILE.read_text(), re.M)
    assert match, "Dockerfile must set FORWARDED_ALLOW_IPS"
    return match.group(1)


def test_dockerfile_enables_proxy_headers():
    cmd = _dockerfile_cmd()
    assert "--proxy-headers" in cmd
    assert "--forwarded-allow-ips" in cmd
    assert cmd[cmd.index("--forwarded-allow-ips") + 1] == "$FORWARDED_ALLOW_IPS"
    assert "*" not in _forwarded_allow_ips()


@pytest.fixture
def via_traefik(monkeypatch):
    limiter.reset()
    app = ProxyHeadersMiddleware(create_app(), trusted_hosts=_forwarded_allow_ips())

    async def hit(path: str, client_ip: str, n: int, spoofed: str | None = None) -> list[int]:
        # Traefik appends the address it saw to whatever the client sent.
        xff = f"{spoofed}, {client_ip}" if spoofed else client_ip
        transport = httpx.ASGITransport(app=app, client=(TRAEFIK, 40000))
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as c:
            return [
                (await c.post(path, headers={"X-Forwarded-For": xff})).status_code
                for _ in range(n)
            ]

    yield lambda *a, **kw: asyncio.run(hit(*a, **kw))
    limiter.reset()


def test_refresh_is_rate_limited_per_client(via_traefik):
    codes = via_traefik("/auth/refresh", "203.0.113.7", 31)
    assert codes[:30] == [401] * 30  # no cookie, but each attempt counts
    assert codes[30] == 429


def test_clients_behind_proxy_do_not_share_a_bucket(via_traefik):
    via_traefik("/auth/refresh", "203.0.113.7", 31)
    assert via_traefik("/auth/refresh", "198.51.100.9", 1) == [401]


def test_client_cannot_dodge_limit_by_spoofing_forwarded_for(via_traefik):
    via_traefik("/auth/refresh", "203.0.113.7", 30)
    assert via_traefik("/auth/refresh", "203.0.113.7", 1, spoofed="1.2.3.4") == [429]
