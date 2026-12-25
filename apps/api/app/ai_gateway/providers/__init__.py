"""
Provider adapters (SPEC-ai-gateway R8). Each adapter builds the exact body it
sends (so the gateway can hash it for the ledger), calls its provider, and
returns the text with the token counts the provider reported, or None.

The request shapes and parameters are the ones used before the gateway, with
two defects fixed: OpenAI and OpenRouter now send the caller's system prompt, and azure_openai has an adapter.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ChatRequest:
    model: str
    system_prompt: str
    prompt: str
    # The prompt template the request was built from; the fake provider
    # answers by it. Not sent to the provider.
    template_id: str | None = None


@dataclass(frozen=True)
class ChatResult:
    text: str
    tokens_in: int | None
    tokens_out: int | None
    # The ledger row of this call; the gateway sets it
    run_id: uuid.UUID | None = None


class Adapter(Protocol):
    name: str
    # The model embed() uses, or None when the provider has no embeddings
    embedding_model: str | None

    def body(self, req: ChatRequest) -> dict[str, Any]:
        """The exact request body this adapter sends for req."""
        ...

    def chat(
        self, req: ChatRequest, *, api_key: str, base_url: str | None
    ) -> ChatResult: ...

    def embed(self, text: str, *, api_key: str, base_url: str | None) -> list[float]:
        """An embedding vector, or [] when the provider has none."""
        ...


def get_adapter(provider: str) -> Adapter:
    from app.ai_gateway.providers.anthropic import AnthropicAdapter
    from app.ai_gateway.providers.ollama import OllamaAdapter
    from app.ai_gateway.providers.openai_compat import (
        AzureOpenAIAdapter,
        GoogleAdapter,
        OpenAIAdapter,
        OpenRouterAdapter,
    )

    adapters: dict[str, Adapter] = {
        "openai": OpenAIAdapter(),
        "openrouter": OpenRouterAdapter(),
        "google": GoogleAdapter(),
        "azure_openai": AzureOpenAIAdapter(),
        "anthropic": AnthropicAdapter(),
        "ollama": OllamaAdapter(),
    }
    try:
        return adapters[provider]
    except KeyError:
        raise ValueError(f"Unsupported AI provider: {provider}") from None
