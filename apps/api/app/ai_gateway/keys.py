"""
Provider keys (SPEC-ai-gateway R3). Personal mode uses the requester's own
key; work on a journal's manuscript uses the journal's default key only.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models.ai_run import KeySource

_DEFAULT_MODELS = {
    "openai": "gpt-6.2-sol",
    "anthropic": "claude-sonnet-5-5",
    "google": "gemini-3.8-flash",
    "openrouter": "anthropic/claude-sonnet-5.5",
    "ollama": "gemma4",
}


@dataclass(frozen=True)
class Key:
    provider: str
    model: str
    api_key: str
    base_url: str | None
    source: KeySource

    def __repr__(self) -> str:  # never show the key
        return f"Key({self.provider!r}, {self.model!r}, source={self.source.value})"


class NoKeyError(ValueError):
    """No usable key for this call."""


def default_model(provider: str) -> str:
    return _DEFAULT_MODELS.get(provider, "gpt-6.2-sol")


def personal_key(
    db: Session, owner_id: uuid.UUID | str, provider: str | None = None
) -> Key:
    """The owner's active config for provider, or their first active one."""
    from app.models.ai_provider_config import AIProviderConfig
    from app.services.ai_provider_service import AIProviderService

    query = db.query(AIProviderConfig).filter(
        AIProviderConfig.owner_id == owner_id,
        AIProviderConfig.is_active == True,  # noqa: E712
    )
    if provider:
        query = query.filter(AIProviderConfig.provider == provider)
    config = query.first()
    if config is None:
        raise NoKeyError(
            "No active AI provider configuration found. "
            "Please add your API key in Settings → AI Providers."
        )
    return Key(
        provider=config.provider,
        model=config.preferred_model or default_model(config.provider),
        api_key=AIProviderService().decrypt_key(config.encrypted_api_key),
        base_url=config.base_url,
        source=KeySource.USER,
    )


def journal_key(config) -> Key:
    """The key of a journal config the policy check chose (R3)."""
    from app.services.ai_provider_service import AIProviderService

    return Key(
        provider=config.provider,
        model=config.preferred_model or default_model(config.provider),
        api_key=AIProviderService().decrypt_key(config.encrypted_api_key),
        base_url=config.base_url,
        source=KeySource.JOURNAL,
    )
