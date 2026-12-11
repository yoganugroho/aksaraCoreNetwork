from __future__ import annotations

from typing import Any

from app.ai_gateway.providers import ChatRequest, ChatResult
from app.core.url_safety import check_base_url

DEFAULT_URL = "http://localhost:11434"


class OllamaAdapter:
    name = "ollama"
    embedding_model = None

    def body(self, req: ChatRequest) -> dict[str, Any]:
        return {
            "model": req.model,
            "prompt": f"{req.system_prompt}\n\n{req.prompt}",
            "stream": False,
            "format": "json",
        }

    def chat(
        self, req: ChatRequest, *, api_key: str, base_url: str | None
    ) -> ChatResult:
        import httpx

        # Re-check at use time: stored rows may predate validation, and DNS
        # may have changed since the URL was saved.
        url = check_base_url(self.name, base_url) or DEFAULT_URL
        resp = httpx.post(f"{url}/api/generate", json=self.body(req), timeout=300.0)
        resp.raise_for_status()
        data = resp.json()
        return ChatResult(
            text=data.get("response", ""),
            tokens_in=data.get("prompt_eval_count"),
            tokens_out=data.get("eval_count"),
        )

    def embed(self, text: str, *, api_key: str, base_url: str | None) -> list[float]:
        return []  # as before: BM25-only retrieval
