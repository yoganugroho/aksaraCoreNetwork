"""
AI Provider (BYOK) schemas.
API keys are WRITE-ONLY — they're never returned in responses.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.url_safety import check_base_url


class AIProviderConfigCreate(BaseModel):
    """Request to add a new AI provider API key."""

    provider: str = Field(
        description="Provider: openai | anthropic | google | openrouter | azure_openai | ollama",
        examples=["openai"],
    )
    api_key: str = Field(
        min_length=1,
        max_length=500,
        description="Raw API key (encrypted at rest, never returned in responses)",
    )
    base_url: str | None = Field(
        default=None,
        description="Custom base URL (Azure OpenAI, or Ollama when local LLMs are enabled)",
        examples=["https://ollama.example.org"],
    )
    preferred_model: str | None = Field(
        default=None,
        description="Default model to use for this provider",
        examples=["gpt-6.2-sol", "claude-sonnet-5-5"],
    )

    @field_validator("provider")
    @classmethod
    def validate_provider(cls, v: str) -> str:
        allowed = {
            "openai",
            "anthropic",
            "google",
            "openrouter",
            "azure_openai",
            "ollama",
        }
        if v not in allowed:
            raise ValueError(f"Provider must be one of: {sorted(allowed)}")
        return v

    @field_validator("api_key")
    @classmethod
    def strip_api_key(cls, v: str) -> str:
        return v.strip()

    @model_validator(mode="after")
    def validate_base_url(self) -> AIProviderConfigCreate:
        # Static checks only; the service resolves DNS before storing.
        self.base_url = check_base_url(self.provider, self.base_url, resolve=False)
        return self


class AIProviderConfigRead(BaseModel):
    """Response schema — API key is NEVER included."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    provider: str
    base_url: str | None = None
    preferred_model: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime

    # Mask the key to confirm it exists without exposing it
    @property
    def has_key(self) -> bool:
        return True  # If this record exists, a key is set


class AIProviderConfigList(BaseModel):
    items: list[AIProviderConfigRead]
    # Whether AI is turned on for this site (FEATURE_AI_REVIEWER); with it off,
    # every AI request is refused as "ai-disabled", keys or not.
    ai_enabled: bool


# ── Journal keys (SPEC-ai-gateway R3) ─────────────────────────────────────


class JournalAIProviderConfigCreate(AIProviderConfigCreate):
    """A journal's key. The first one, or one sent with is_default, is the default."""

    is_default: bool = False


class JournalAIProviderConfigRead(BaseModel):
    """Never the key: only its last four characters, and none for a short key."""

    id: uuid.UUID
    provider: str
    base_url: str | None = None
    preferred_model: str | None = None
    is_active: bool
    is_default: bool
    key_last4: str | None
    created_at: datetime
    updated_at: datetime


class JournalAIProviderConfigList(BaseModel):
    items: list[JournalAIProviderConfigRead]
