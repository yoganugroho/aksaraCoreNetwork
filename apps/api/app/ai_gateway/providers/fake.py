"""
The fake provider: what the test suite and `make eval` use instead of a real
one. It answers from recorded responses in a folder,
`<root>/<template_id>/<case>.txt`, and keeps every request it was sent.

It isn't in get_adapter(), and "fake" isn't a provider a config can be saved
with, so only code that constructs it can use it.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from app.ai_gateway.providers import ChatRequest, ChatResult

EMBEDDING_DIM = 1536  # manuscript_sections.embedding


class FakeProvider:
    name = "fake"
    embedding_model = "fake-embedding"

    def __init__(self, root: Path, case: str = "default") -> None:
        self.root = Path(root)
        self.case = case
        self.received: list[ChatRequest] = []
        self.embedded: list[str] = []

    def body(self, req: ChatRequest) -> dict[str, Any]:
        return {
            "model": req.model,
            "system": req.system_prompt,
            "prompt": req.prompt,
            "template_id": req.template_id,
        }

    def chat(
        self, req: ChatRequest, *, api_key: str, base_url: str | None
    ) -> ChatResult:
        self.received.append(req)
        folder = self.root / str(req.template_id)
        for case in (self.case, "default"):
            path = folder / f"{case}.txt"
            if path.is_file():
                return ChatResult(
                    text=path.read_text(), tokens_in=None, tokens_out=None
                )
        raise LookupError(
            f"No recorded answer for template {req.template_id!r}, case {self.case!r}"
            f" (looked in {folder})"
        )

    def embed(self, text: str, *, api_key: str, base_url: str | None) -> list[float]:
        """A deterministic vector, so retrieval tests are repeatable."""
        self.embedded.append(text)
        seed = hashlib.sha256(text.encode()).digest()
        return [(seed[i % len(seed)] - 128) / 128 for i in range(EMBEDDING_DIM)]
