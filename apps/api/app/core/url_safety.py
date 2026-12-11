"""
Validation for user-supplied AI provider base URLs (SSRF guard).

Only azure_openai and ollama take a custom base_url (ollama only when
feature_local_llm is on). URLs must be https and resolve to public
addresses, unless the host is in settings.ai_base_url_allowlist — the
operator's escape hatch for e.g. an Ollama container on the internal network.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

from app.core.config import settings

BASE_URL_PROVIDERS = {"azure_openai", "ollama"}


class UnsafeURLError(ValueError):
    """The base URL is not allowed for this provider."""


def _is_allowlisted(host: str, port: int | None) -> bool:
    allow = {entry.lower() for entry in settings.ai_base_url_allowlist}
    return host in allow or (port is not None and f"{host}:{port}" in allow)


def _resolve(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"base_url host '{host}' does not resolve") from exc
    return [ipaddress.ip_address(info[4][0].split("%")[0]) for info in infos]


def _is_public(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    # Allowlist, not a denylist: is_global is False for every special-purpose
    # range, including CGNAT 100.64.0.0/10, which is_private does not cover
    # (Alibaba Cloud metadata 100.100.100.200, Tailscale, cloud-internal).
    return addr.is_global and not addr.is_multicast


def check_base_url(
    provider: str, base_url: str | None, *, resolve: bool = True
) -> str | None:
    """
    Return base_url unchanged if it is allowed for provider, else raise
    UnsafeURLError. resolve=False skips the DNS check (for request
    validation, where blocking lookups don't belong); callers that are about
    to fetch the URL must use resolve=True.
    """
    if base_url is None or base_url.strip() == "":
        return None
    base_url = base_url.strip()

    if provider not in BASE_URL_PROVIDERS:
        raise UnsafeURLError(f"Provider '{provider}' does not accept a custom base_url")
    if provider == "ollama" and not settings.feature_local_llm:
        raise UnsafeURLError("Local LLM support is disabled")

    parts = urlsplit(base_url)
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or not host:
        raise UnsafeURLError("base_url must be an http(s) URL with a host")
    if parts.username or parts.password:
        raise UnsafeURLError("base_url must not contain credentials")
    try:
        port = parts.port
    except ValueError as exc:
        raise UnsafeURLError("base_url has an invalid port") from exc

    if _is_allowlisted(host, port):
        return base_url
    if parts.scheme != "https":
        raise UnsafeURLError("base_url must use https")

    if resolve:
        for addr in _resolve(host):
            if not _is_public(addr):
                raise UnsafeURLError("base_url resolves to a non-public address")
    else:
        # Still reject literal private IPs without a lookup.
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            literal = None
        if literal is not None and not _is_public(literal):
            raise UnsafeURLError("base_url resolves to a non-public address")
    return base_url
