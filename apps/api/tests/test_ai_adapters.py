"""
Provider adapters and the fake provider (SPEC-ai-gateway R1, R5, R8; task
G2). No network and no database: the SDK clients and httpx are replaced with
recorders, and each test checks the exact request an adapter sends.
"""

import socket
from types import SimpleNamespace

import pytest

from app.ai_gateway.providers import (
    ChatRequest,
    ChatResult,
    get_adapter,
)
from app.ai_gateway.providers import openai_compat as openai_compat_mod
from app.ai_gateway.providers.fake import FakeProvider
from app.core import url_safety
from app.core.config import settings
from app.core.url_safety import UnsafeURLError

REQ = ChatRequest(model="m-1", system_prompt="SYSTEM", prompt="PROMPT", template_id="t")


# ── Recorders ─────────────────────────────────────────────────────────────


class _OpenAIRecorder:
    """Stands in for openai.OpenAI / AzureOpenAI; records every call."""

    calls: list = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        type(self).calls.append(("client", kwargs))
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._chat))
        self.embeddings = SimpleNamespace(create=self._embed)

    def _chat(self, **kwargs):
        type(self).calls.append(("chat", kwargs))
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": 1}'))],
            usage=SimpleNamespace(prompt_tokens=11, completion_tokens=22),
        )

    def _embed(self, **kwargs):
        type(self).calls.append(("embed", kwargs))
        return SimpleNamespace(data=[SimpleNamespace(embedding=[0.1, 0.2])])


@pytest.fixture
def openai_sdk(monkeypatch):
    import openai

    _OpenAIRecorder.calls = []
    monkeypatch.setattr(openai, "OpenAI", _OpenAIRecorder)
    monkeypatch.setattr(openai, "AzureOpenAI", _OpenAIRecorder)
    return _OpenAIRecorder.calls


@pytest.fixture
def anthropic_sdk(monkeypatch):
    import anthropic

    calls = []

    class Client:
        def __init__(self, **kwargs):
            calls.append(("client", kwargs))
            self.messages = SimpleNamespace(create=self._create)

        def _create(self, **kwargs):
            calls.append(("chat", kwargs))
            return SimpleNamespace(
                content=[SimpleNamespace(text="answer")],
                usage=SimpleNamespace(input_tokens=5, output_tokens=7),
            )

    monkeypatch.setattr(anthropic, "Anthropic", Client)
    return calls


@pytest.fixture
def dns(monkeypatch):
    table = {}

    def fake_getaddrinfo(host, *_a, **_k):
        if host not in table:
            raise socket.gaierror("no such host")
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in table[host]
        ]

    monkeypatch.setattr(url_safety.socket, "getaddrinfo", fake_getaddrinfo)
    return table


@pytest.fixture
def http_post(monkeypatch):
    """httpx.post as the Ollama adapter calls it."""
    import httpx

    calls = []
    answer = {"response": '{"ok": 1}', "prompt_eval_count": 30, "eval_count": 40}

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return httpx.Response(200, json=answer, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    return calls


def _sent(calls, kind):
    return [kwargs for k, kwargs in calls if k == kind]


# ── OpenAI-compatible chat ────────────────────────────────────────────────


def test_openai_chat_request(openai_sdk):
    result = get_adapter("openai").chat(
        REQ, api_key="sk-1", base_url="https://ignored.example"
    )
    assert result == ChatResult(text='{"ok": 1}', tokens_in=11, tokens_out=22)
    assert _sent(openai_sdk, "client") == [{"api_key": "sk-1", "base_url": None}]
    assert _sent(openai_sdk, "chat") == [get_adapter("openai").body(REQ)]
    assert get_adapter("openai").body(REQ) == {
        "model": "m-1",
        "messages": [
            {"role": "system", "content": "SYSTEM"},
            {"role": "user", "content": "PROMPT"},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.3,
        "max_tokens": 4096,
    }


@pytest.mark.parametrize("provider", ["openai", "openrouter"])
def test_openai_and_openrouter_send_the_callers_system_prompt(openai_sdk, provider):
    """Defect fix (R8): the old path always sent the review system prompt."""
    req = ChatRequest(model="m", system_prompt="EXTRACT METADATA", prompt="p")
    get_adapter(provider).chat(req, api_key="k", base_url=None)
    (sent,) = _sent(openai_sdk, "chat")
    assert sent["messages"][0] == {"role": "system", "content": "EXTRACT METADATA"}


def test_openrouter_uses_its_endpoint(openai_sdk):
    get_adapter("openrouter").chat(REQ, api_key="k", base_url="https://evil.example")
    assert _sent(openai_sdk, "client") == [
        {"api_key": "k", "base_url": "https://openrouter.ai/api/v1"}
    ]


def test_google_uses_its_openai_compatible_endpoint(openai_sdk):
    get_adapter("google").chat(REQ, api_key="k", base_url=None)
    assert _sent(openai_sdk, "client") == [
        {
            "api_key": "k",
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        }
    ]
    assert _sent(openai_sdk, "chat")[0]["messages"][0]["content"] == "SYSTEM"


def test_missing_usage_gives_empty_tokens(openai_sdk, monkeypatch):
    def no_usage(self, **kwargs):
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=None))], usage=None
        )

    monkeypatch.setattr(_OpenAIRecorder, "_chat", no_usage)
    assert get_adapter("openai").chat(REQ, api_key="k", base_url=None) == ChatResult(
        text="", tokens_in=None, tokens_out=None
    )


# ── Azure OpenAI ──────────────────────────────────────────────────────────


def test_azure_openai_chat_succeeds(openai_sdk, dns):
    """Defect fix (R8): azure_openai could be saved, but every call failed."""
    dns["acme.openai.azure.com"] = ["20.1.2.3"]
    result = get_adapter("azure_openai").chat(
        REQ, api_key="az-key", base_url="https://acme.openai.azure.com"
    )
    assert result.text == '{"ok": 1}'
    assert _sent(openai_sdk, "client") == [
        {
            "api_key": "az-key",
            "azure_endpoint": "https://acme.openai.azure.com",
            "api_version": openai_compat_mod.AZURE_API_VERSION,
        }
    ]
    # The model is the deployment name
    assert _sent(openai_sdk, "chat")[0]["model"] == "m-1"


def test_azure_needs_a_safe_base_url(openai_sdk, dns):
    dns["internal.example"] = ["10.0.0.5"]
    with pytest.raises(UnsafeURLError):
        get_adapter("azure_openai").chat(
            REQ, api_key="k", base_url="https://internal.example"
        )
    with pytest.raises(ValueError, match="base URL"):
        get_adapter("azure_openai").chat(REQ, api_key="k", base_url=None)
    assert _sent(openai_sdk, "chat") == []


# ── Anthropic ─────────────────────────────────────────────────────────────


def test_anthropic_chat_request(anthropic_sdk):
    result = get_adapter("anthropic").chat(REQ, api_key="ak", base_url=None)
    assert result == ChatResult(text="answer", tokens_in=5, tokens_out=7)
    assert _sent(anthropic_sdk, "client") == [{"api_key": "ak"}]
    assert _sent(anthropic_sdk, "chat") == [
        {
            "model": "m-1",
            "max_tokens": 4096,
            "system": "SYSTEM",
            "messages": [{"role": "user", "content": "PROMPT"}],
            "temperature": 0.3,
        }
    ]


# ── Ollama ────────────────────────────────────────────────────────────────


def test_ollama_chat_request_and_token_counts(http_post):
    result = get_adapter("ollama").chat(REQ, api_key="", base_url=None)
    assert result == ChatResult(text='{"ok": 1}', tokens_in=30, tokens_out=40)
    assert http_post == [
        (
            "http://localhost:11434/api/generate",
            {
                "json": {
                    "model": "m-1",
                    "prompt": "SYSTEM\n\nPROMPT",
                    "stream": False,
                    "format": "json",
                },
                "timeout": 300.0,
            },
        )
    ]


def test_ollama_rechecks_the_base_url(http_post, dns, monkeypatch):
    monkeypatch.setattr(settings, "feature_local_llm", True)
    dns["ollama.internal"] = ["10.0.0.9"]
    with pytest.raises(UnsafeURLError):
        get_adapter("ollama").chat(REQ, api_key="", base_url="https://ollama.internal")
    assert http_post == []

    monkeypatch.setattr(settings, "ai_base_url_allowlist", ["ollama.internal"])
    get_adapter("ollama").chat(REQ, api_key="", base_url="https://ollama.internal")
    assert http_post[0][0] == "https://ollama.internal/api/generate"


def test_ollama_without_counts_gives_empty_tokens(monkeypatch):
    import httpx

    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **k: httpx.Response(
            200, json={"response": "x"}, request=httpx.Request("POST", url)
        ),
    )
    assert get_adapter("ollama").chat(REQ, api_key="", base_url=None) == ChatResult(
        text="x", tokens_in=None, tokens_out=None
    )


# ── Embeddings: as _compute_embedding does today ──────────────────────────


@pytest.mark.parametrize(
    "provider, base_url, model",
    [
        ("openai", None, "text-embedding-3-small"),
        ("openrouter", "https://openrouter.ai/api/v1", "text-embedding-3-small"),
        (
            "google",
            "https://generativelanguage.googleapis.com/v1beta/openai/",
            "text-embedding-004",
        ),
    ],
)
def test_embeddings(openai_sdk, provider, base_url, model):
    text = "x" * 9000
    assert get_adapter(provider).embed(text, api_key="k", base_url=None) == [0.1, 0.2]
    assert _sent(openai_sdk, "client") == [{"api_key": "k", "base_url": base_url}]
    assert _sent(openai_sdk, "embed") == [{"input": "x" * 8191, "model": model}]


@pytest.mark.parametrize("provider", ["anthropic", "ollama", "azure_openai"])
def test_providers_without_embeddings_return_empty(openai_sdk, provider):
    assert get_adapter(provider).embed("text", api_key="k", base_url=None) == []
    assert openai_sdk == []


def test_unknown_provider():
    with pytest.raises(ValueError, match="Unsupported AI provider: acme"):
        get_adapter("acme")
    with pytest.raises(ValueError):
        get_adapter("fake")  # only tests and evals construct it


def test_every_supported_provider_has_an_adapter():
    from app.services.ai_provider_service import SUPPORTED_PROVIDERS

    for provider in SUPPORTED_PROVIDERS:
        assert get_adapter(provider).name == provider


# ── Fake provider ─────────────────────────────────────────────────────────


@pytest.fixture
def recordings(tmp_path):
    (tmp_path / "review.system").mkdir()
    (tmp_path / "review.system" / "default.txt").write_text('{"summary": "default"}')
    (tmp_path / "review.system" / "short-paper.txt").write_text('{"summary": "short"}')
    return tmp_path


def test_fake_answers_from_recordings_and_records_requests(recordings):
    fake = FakeProvider(recordings)
    req = ChatRequest(
        model="fake-1", system_prompt="S", prompt="P", template_id="review.system"
    )
    assert fake.chat(req, api_key="", base_url=None).text == '{"summary": "default"}'
    fake.case = "short-paper"
    result = fake.chat(req, api_key="", base_url=None)
    assert result == ChatResult(
        text='{"summary": "short"}', tokens_in=None, tokens_out=None
    )
    assert fake.received == [req, req]


def test_fake_without_a_recording_fails_loudly(recordings):
    fake = FakeProvider(recordings, case="missing")
    with pytest.raises(LookupError, match="review.other"):
        fake.chat(
            ChatRequest(
                model="f", system_prompt="", prompt="", template_id="review.other"
            ),
            api_key="",
            base_url=None,
        )


def test_fake_embeddings_are_deterministic(recordings):
    fake = FakeProvider(recordings)
    a = fake.embed("hello", api_key="", base_url=None)
    assert len(a) == 1536
    assert a == fake.embed("hello", api_key="", base_url=None)
    assert a != fake.embed("other", api_key="", base_url=None)
    assert fake.embedded == ["hello", "hello", "other"]


def test_fake_cannot_be_saved_as_a_provider_config():
    from pydantic import ValidationError

    from app.schemas.ai_provider import AIProviderConfigCreate

    with pytest.raises(ValidationError):
        AIProviderConfigCreate(provider="fake", api_key="k")
