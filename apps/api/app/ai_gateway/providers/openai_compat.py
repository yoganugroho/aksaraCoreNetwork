"""OpenAI and the providers reached through the OpenAI SDK."""

from __future__ import annotations

from typing import Any

from app.ai_gateway.providers import ChatRequest, ChatResult
from app.core.url_safety import check_base_url

# Azure OpenAI's GA data-plane API version
AZURE_API_VERSION = "2024-10-21"
_EMBED_INPUT_LIMIT = 8191


class OpenAIAdapter:
    name = "openai"
    # Fixed endpoint: a stored base_url is ignored (SSRF guard)
    base_url: str | None = None
    embedding_model: str | None = "text-embedding-3-small"

    def client(self, api_key: str, base_url: str | None) -> Any:
        from openai import OpenAI

        return OpenAI(api_key=api_key, base_url=self.base_url)

    def body(self, req: ChatRequest) -> dict[str, Any]:
        return {
            "model": req.model,
            "messages": [
                {"role": "system", "content": req.system_prompt},
                {"role": "user", "content": req.prompt},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.3,
            "max_tokens": 4096,
        }

    def chat(
        self, req: ChatRequest, *, api_key: str, base_url: str | None
    ) -> ChatResult:
        client = self.client(api_key, base_url)
        response = client.chat.completions.create(**self.body(req))
        usage = response.usage
        return ChatResult(
            text=response.choices[0].message.content or "",
            tokens_in=usage.prompt_tokens if usage else None,
            tokens_out=usage.completion_tokens if usage else None,
        )

    def embed(self, text: str, *, api_key: str, base_url: str | None) -> list[float]:
        if self.embedding_model is None:
            return []
        client = self.client(api_key, base_url)
        response = client.embeddings.create(
            input=text[:_EMBED_INPUT_LIMIT], model=self.embedding_model
        )
        return response.data[0].embedding


class OpenRouterAdapter(OpenAIAdapter):
    name = "openrouter"
    base_url = "https://openrouter.ai/api/v1"


class GoogleAdapter(OpenAIAdapter):
    name = "google"
    base_url = "https://generativelanguage.googleapis.com/v1beta/openai/"
    embedding_model = "text-embedding-004"


class AzureOpenAIAdapter(OpenAIAdapter):
    """The config's base URL is the resource endpoint; the model is the deployment."""

    name = "azure_openai"
    embedding_model = None  # as before: no embeddings through Azure

    def client(self, api_key: str, base_url: str | None) -> Any:
        from openai import AzureOpenAI

        # Re-check at use time: stored rows may predate validation, and DNS
        # may have changed since the URL was saved.
        endpoint = check_base_url(self.name, base_url)
        if endpoint is None:
            raise ValueError("azure_openai needs the resource's base URL")
        return AzureOpenAI(
            api_key=api_key, azure_endpoint=endpoint, api_version=AZURE_API_VERSION
        )
