"""One question to the AI, through the gateway."""

from __future__ import annotations

from app.ai_gateway import gateway
from app.ai_gateway.keys import Key
from app.ai_gateway.prompts import Prompt
from app.ai_gateway.providers import ChatRequest, ChatResult


def ask(key: Key, template: Prompt, prompt: str) -> ChatResult:
    """`key` comes from gateway.resolve_key(). On a journal's manuscript the
    gateway takes the journal's key itself and accepts no other."""
    journal = gateway.current().journal_id is not None
    return gateway.run(
        ChatRequest(
            model=key.model,
            system_prompt=template.text,
            prompt=prompt,
            template_id=template.id,
        ),
        key=None if journal else key,
        template=template,
    )
