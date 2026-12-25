"""
SSRF guard for user-supplied AI provider base URLs. No network: DNS and
outbound HTTP are patched.
"""

import asyncio
import socket

import httpx
import pytest
from pydantic import ValidationError

from app.ai_gateway.keys import Key
from app.ai_gateway.prompts import get_prompt
from app.ai_review.ask import ask
from app.core import url_safety
from app.core.config import settings
from app.core.url_safety import UnsafeURLError, check_base_url
from app.models.ai_run import KeySource
from app.schemas.ai_provider import AIProviderConfigCreate
from app.services import ai_provider_service


@pytest.fixture(autouse=True)
def _ai_on(monkeypatch):
    """The worker tests make AI calls, so AI is on even in `make test-api-ai-off`."""
    monkeypatch.setattr(settings, "feature_ai_reviewer", True)


@pytest.fixture
def dns(monkeypatch):
    """Map hostnames to IPs without touching the network."""
    table = {}

    def fake_getaddrinfo(host, *_args, **_kwargs):
        if host not in table:
            raise socket.gaierror("no such host")
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in table[host]
        ]

    monkeypatch.setattr(url_safety.socket, "getaddrinfo", fake_getaddrinfo)
    return table


@pytest.fixture
def local_llm(monkeypatch):
    monkeypatch.setattr(settings, "feature_local_llm", True)


@pytest.mark.parametrize("provider", ["openai", "anthropic", "google", "openrouter"])
def test_base_url_rejected_for_fixed_endpoint_providers(provider):
    with pytest.raises(ValidationError):
        AIProviderConfigCreate(
            provider=provider, api_key="k", base_url="https://evil.example"
        )


def test_ollama_base_url_rejected_when_local_llm_disabled(monkeypatch):
    monkeypatch.setattr(settings, "feature_local_llm", False)
    with pytest.raises(ValidationError):
        AIProviderConfigCreate(
            provider="ollama", api_key="k", base_url="https://ollama.example"
        )


@pytest.mark.parametrize(
    "url",
    [
        "http://api.example.com",  # not https
        "https://169.254.169.254/latest",  # cloud metadata, literal IP
        "https://127.0.0.1",
        "https://[::1]",
        "https://user:pw@api.example.com",
        "file:///etc/passwd",
    ],
)
def test_schema_rejects_unsafe_azure_urls(url):
    with pytest.raises(ValidationError):
        AIProviderConfigCreate(provider="azure_openai", api_key="k", base_url=url)


def test_schema_accepts_public_https_azure_url():
    cfg = AIProviderConfigCreate(
        provider="azure_openai", api_key="k", base_url="https://acme.openai.azure.com"
    )
    assert cfg.base_url == "https://acme.openai.azure.com"


@pytest.mark.parametrize(
    "ip",
    [
        "10.0.0.5",
        "172.18.0.3",
        "192.168.1.1",
        "127.0.0.1",
        "169.254.169.254",
        "::1",
        "fe80::1",
        "0.0.0.0",
        "100.64.0.1",  # CGNAT / shared address space (Tailscale, cloud-internal)
        "100.100.100.200",  # Alibaba Cloud metadata endpoint (inside 100.64.0.0/10)
    ],
)
def test_hostname_resolving_to_internal_address_rejected(dns, ip):
    dns["sneaky.example"] = [ip]
    with pytest.raises(UnsafeURLError, match="non-public"):
        check_base_url("azure_openai", "https://sneaky.example")


def test_any_internal_address_in_dns_answer_rejects(dns):
    dns["mixed.example"] = ["20.1.2.3", "10.0.0.1"]
    with pytest.raises(UnsafeURLError):
        check_base_url("azure_openai", "https://mixed.example")


def test_public_hostname_accepted(dns):
    dns["acme.openai.azure.com"] = ["20.1.2.3"]
    assert (
        check_base_url("azure_openai", "https://acme.openai.azure.com")
        == "https://acme.openai.azure.com"
    )


def test_allowlisted_internal_host_accepted(dns, local_llm, monkeypatch):
    monkeypatch.setattr(settings, "ai_base_url_allowlist", ["ollama:11434"])
    dns["ollama"] = ["172.18.0.9"]
    assert check_base_url("ollama", "http://ollama:11434") == "http://ollama:11434"
    with pytest.raises(UnsafeURLError):
        check_base_url("ollama", "http://ollama:8080")


def test_create_config_resolves_dns_before_storing(dns):
    dns["sneaky.example"] = ["10.0.0.5"]
    service = ai_provider_service.AIProviderService(db=object())
    with pytest.raises(Exception) as exc:
        asyncio.run(
            service.create_config(
                owner_id=None,
                provider="azure_openai",
                raw_api_key="k",
                base_url="https://sneaky.example",
            )
        )
    assert getattr(exc.value, "status_code", None) == 400


class _FakeAsyncClient:
    """Records requested URLs; returns a 401 with a body that must not leak."""

    requested: list[str] = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **kwargs):
        _FakeAsyncClient.requested.append(url)
        return httpx.Response(401, text="SECRET-INTERNAL-BODY")


@pytest.fixture
def fake_http(monkeypatch):
    _FakeAsyncClient.requested = []
    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    return _FakeAsyncClient.requested


def test_test_endpoint_never_echoes_upstream_body(fake_http):
    result = asyncio.run(ai_provider_service._test_provider("anthropic", "k", None))
    assert result["status"] == "error"
    assert "SECRET-INTERNAL-BODY" not in str(result)


def test_test_endpoint_ignores_stored_openai_base_url(fake_http):
    # Rows saved before validation may carry an internal base_url.
    asyncio.run(
        ai_provider_service._test_provider("openai", "k", "http://10.0.0.5:6379")
    )
    assert fake_http == ["https://api.openai.com/v1/models"]


def test_test_endpoint_refuses_internal_ollama_url(fake_http, dns, local_llm):
    dns["internal.example"] = ["10.0.0.5"]
    result = asyncio.run(
        ai_provider_service._test_provider("ollama", "k", "https://internal.example")
    )
    assert result["status"] == "error"
    assert fake_http == []


@pytest.fixture
def gateway_ctx(monkeypatch):
    """The worker's calls go through the gateway (SPEC-ai-gateway R8): give
    them a context, and keep the ledger rows in memory (no database here)."""
    from app.ai_gateway import gateway, ledger
    from app.models.ai_run import Audience
    from app.models.domain_event import ActorType

    rows = []
    monkeypatch.setattr(ledger, "record", lambda **fields: rows.append(fields))
    with gateway.context(
        assistant="PERSONAL_REVIEW",
        audience=Audience.OWNER,
        requester_type=ActorType.USER,
    ):
        yield rows


PROMPT = get_prompt("metadata.system", 1)


def _key(provider, model, base_url):
    return Key(provider, model, "k", base_url, KeySource.USER)


def test_worker_refuses_internal_ollama_url(monkeypatch, dns, local_llm, gateway_ctx):
    dns["internal.example"] = ["10.0.0.5"]
    posted = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: posted.append(url))
    with pytest.raises(UnsafeURLError):
        ask(_key("ollama", "llama3", "https://internal.example"), PROMPT, "p")
    assert posted == []
    assert [r["reason"] for r in gateway_ctx] == ["UnsafeURLError"]


def test_worker_ignores_stored_openai_base_url(monkeypatch, gateway_ctx):
    seen = {}

    class FakeOpenAI:
        def __init__(self, api_key, base_url=None):
            seen["base_url"] = base_url
            raise RuntimeError("stop")

    import openai

    monkeypatch.setattr(openai, "OpenAI", FakeOpenAI)
    with pytest.raises(RuntimeError, match="stop"):
        ask(_key("openai", "gpt-4o", "http://169.254.169.254"), PROMPT, "p")
    assert seen["base_url"] is None
