from __future__ import annotations

from typing import Any

from app.ai_gateway.providers import ChatRequest, ChatResult


class AnthropicAdapter:
    name = "anthropic"
    embedding_model = None

    def body(self, req: ChatRequest) -> dict[str, Any]:
        return {
            "model": req.model,
            "max_tokens": 4096,
            "system": req.system_prompt,
            "messages": [{"role": "user", "content": req.prompt}],
            "temperature": 0.3,
        }

    def chat(
        self, req: ChatRequest, *, api_key: str, base_url: str | None
    ) -> ChatResult:
        import anthropic

        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(**self.body(req))
        return ChatResult(
            text=response.content[0].text if response.content else "",
            tokens_in=response.usage.input_tokens,
            tokens_out=response.usage.output_tokens,
        )

    def embed(self, text: str, *, api_key: str, base_url: str | None) -> list[float]:
        return []  # no embeddings API: BM25-only retrieval
