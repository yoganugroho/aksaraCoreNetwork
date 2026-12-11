"""
AIProviderConfig model — BYOK vault for per-user AI API keys.
Phase 0: per-user config (no journal_id).
Phase 1: per-journal config with journal_id FK.
"""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class AIProviderConfig(Base):
    """
    Stores encrypted AI provider API keys per user (Phase 0) or journal (Phase 1+).

    Security:
    - `encrypted_api_key` is AES-256 (Fernet) encrypted using ENCRYPTION_KEY env var.
    - Raw keys are NEVER stored or logged.
    - Encryption/decryption happens only in AIProviderService.
    """

    __tablename__ = "ai_provider_configs"
    __table_args__ = (
        # A personal key (owner) or a journal's key, never both (SPEC-ai-gateway R3)
        CheckConstraint(
            "(owner_id IS NULL) <> (journal_id IS NULL)",
            name="ck_ai_provider_configs_owner_or_journal",
        ),
        # At most one default per journal; the default is the one used
        Index(
            "uq_ai_provider_configs_journal_default",
            "journal_id",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )
    # Exactly one of owner_id (personal mode) and journal_id is set
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    journal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "journals.id",
            ondelete="CASCADE",
            name="fk_ai_provider_configs_journal_id",
        ),
        nullable=True,
        index=True,
    )
    is_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    # Provider identity
    # Supported: "openai", "anthropic", "google", "openrouter", "azure_openai", "ollama"
    provider: Mapped[str] = mapped_column(String(50), nullable=False)

    # Encrypted API key (Fernet-encrypted string)
    encrypted_api_key: Mapped[str] = mapped_column(Text, nullable=False)

    # Optional: custom base URL (for Azure OpenAI, Ollama, OpenRouter)
    base_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Preferred model for this provider
    preferred_model: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Active flag — user can disable without deleting
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Relationships
    owner: Mapped[User | None] = relationship("User", lazy="select")  # noqa: F821

    def __repr__(self) -> str:
        return f"<AIProviderConfig provider={self.provider} owner={self.owner_id}>"
