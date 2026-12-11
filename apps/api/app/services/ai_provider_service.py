"""
AIProviderService — BYOK vault: encrypt/decrypt API keys, CRUD provider configs.
Keys are encrypted with Fernet (AES-128-CBC with HMAC-SHA256).
"""

from __future__ import annotations

import asyncio
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_gateway.connection import check_connection as _test_provider
from app.core.secrets import decrypt_secret, encrypt_secret
from app.core.url_safety import UnsafeURLError, check_base_url
from app.models.ai_provider_config import AIProviderConfig

SUPPORTED_PROVIDERS = {
    "openai",
    "anthropic",
    "google",
    "openrouter",
    "azure_openai",
    "ollama",
}


async def _checked_base_url(provider: str, base_url: str | None) -> str | None:
    """Refuse an unsupported provider or an unsafe base URL (resolves DNS)."""
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "type": "https://aksara.science/errors/validation",
                "title": "Unsupported Provider",
                "status": 400,
                "detail": f"Provider '{provider}' is not supported. Use one of: {sorted(SUPPORTED_PROVIDERS)}",
            },
        )
    try:
        return await asyncio.to_thread(check_base_url, provider, base_url)
    except UnsafeURLError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "type": "https://aksara.science/errors/validation",
                "title": "Invalid Base URL",
                "status": 400,
                "detail": str(exc),
            },
        ) from exc


def _not_found(config_id: uuid.UUID) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={
            "type": "https://aksara.science/errors/not-found",
            "title": "Config Not Found",
            "status": 404,
            "detail": f"AI provider config {config_id} not found.",
        },
    )


class AIProviderService:
    """Service for managing BYOK AI provider configurations."""

    def __init__(self, db: AsyncSession | None = None) -> None:
        self.db = db

    # -----------------------------------------------------------------------
    # Encryption (app/core/secrets.py)
    # -----------------------------------------------------------------------

    def encrypt_key(self, raw_api_key: str) -> str:
        """Encrypt an API key using Fernet (AES-128-CBC + HMAC). Returns base64 string."""
        return encrypt_secret(raw_api_key)

    def decrypt_key(self, encrypted_key: str) -> str:
        """Decrypt a stored API key. Raises ValueError if tampered."""
        try:
            return decrypt_secret(encrypted_key)
        except ValueError as exc:
            raise ValueError("Stored API key is corrupted or tampered.") from exc

    # -----------------------------------------------------------------------
    # CRUD (async, requires db)
    # -----------------------------------------------------------------------

    async def _require_db(self) -> AsyncSession:
        if self.db is None:
            raise RuntimeError(
                "AIProviderService requires db session for DB operations."
            )
        return self.db

    async def list_configs(self, owner_id: uuid.UUID) -> list[AIProviderConfig]:
        """List all provider configs for a user (keys are NOT returned raw)."""
        db = await self._require_db()
        stmt = select(AIProviderConfig).where(AIProviderConfig.owner_id == owner_id)
        result = await db.execute(stmt)
        return list(result.scalars().all())

    async def create_config(
        self,
        owner_id: uuid.UUID,
        provider: str,
        raw_api_key: str,
        base_url: str | None = None,
        preferred_model: str | None = None,
    ) -> AIProviderConfig:
        """Store a new provider config with encrypted API key."""
        db = await self._require_db()
        base_url = await _checked_base_url(provider, base_url)

        # Check for existing config for this provider
        stmt = select(AIProviderConfig).where(
            AIProviderConfig.owner_id == owner_id,
            AIProviderConfig.provider == provider,
        )
        existing = (await db.execute(stmt)).scalar_one_or_none()
        if existing:
            # Update instead of duplicate
            existing.encrypted_api_key = self.encrypt_key(raw_api_key)
            if base_url is not None:
                existing.base_url = base_url
            if preferred_model is not None:
                existing.preferred_model = preferred_model
            existing.is_active = True
            await db.commit()
            await db.refresh(existing)
            return existing

        config = AIProviderConfig(
            owner_id=owner_id,
            provider=provider,
            encrypted_api_key=self.encrypt_key(raw_api_key),
            base_url=base_url,
            preferred_model=preferred_model,
        )
        db.add(config)
        await db.commit()
        await db.refresh(config)
        return config

    async def delete_config(self, owner_id: uuid.UUID, config_id: uuid.UUID) -> None:
        """Delete a provider config. Raises 404 if not found or not owned by user."""
        db = await self._require_db()
        stmt = select(AIProviderConfig).where(
            AIProviderConfig.id == config_id,
            AIProviderConfig.owner_id == owner_id,
        )
        config = (await db.execute(stmt)).scalar_one_or_none()
        if config is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "type": "https://aksara.science/errors/not-found",
                    "title": "Config Not Found",
                    "status": 404,
                    "detail": f"AI provider config {config_id} not found.",
                },
            )
        await db.delete(config)
        await db.commit()

    async def test_config(self, owner_id: uuid.UUID, config_id: uuid.UUID) -> dict:
        """Test an API key by making a minimal API call."""
        db = await self._require_db()
        stmt = select(AIProviderConfig).where(
            AIProviderConfig.id == config_id,
            AIProviderConfig.owner_id == owner_id,
        )
        config = (await db.execute(stmt)).scalar_one_or_none()
        if config is None:
            raise HTTPException(status_code=404, detail="Config not found")

        raw_key = self.decrypt_key(config.encrypted_api_key)
        return await _test_provider(config.provider, raw_key, config.base_url)

    # -----------------------------------------------------------------------
    # Journal keys (SPEC-ai-gateway R3): set by the journal's manager. One
    # config per journal is the default, and it is the one the gateway uses.
    # -----------------------------------------------------------------------

    def key_last4(self, config: AIProviderConfig) -> str | None:
        """The key's last four characters; none for a key under 8 characters."""
        key = self.decrypt_key(config.encrypted_api_key)
        return key[-4:] if len(key) >= 8 else None

    async def list_journal_configs(
        self, journal_id: uuid.UUID
    ) -> list[AIProviderConfig]:
        db = await self._require_db()
        result = await db.execute(
            select(AIProviderConfig)
            .where(AIProviderConfig.journal_id == journal_id)
            .order_by(AIProviderConfig.created_at, AIProviderConfig.id)
        )
        return list(result.scalars().all())

    async def _journal_config(
        self, journal_id: uuid.UUID, config_id: uuid.UUID
    ) -> AIProviderConfig:
        db = await self._require_db()
        config = (
            await db.execute(
                select(AIProviderConfig).where(
                    AIProviderConfig.id == config_id,
                    AIProviderConfig.journal_id == journal_id,
                )
            )
        ).scalar_one_or_none()
        if config is None:
            raise _not_found(config_id)
        return config

    async def _make_default(self, config: AIProviderConfig) -> None:
        """Clear the journal's other defaults first: at most one at a time."""
        db = await self._require_db()
        await db.execute(
            update(AIProviderConfig)
            .where(
                AIProviderConfig.journal_id == config.journal_id,
                AIProviderConfig.id != config.id,
                AIProviderConfig.is_default.is_(True),
            )
            .values(is_default=False)
        )
        config.is_default = True

    async def create_journal_config(
        self,
        journal_id: uuid.UUID,
        actor_id: uuid.UUID,
        provider: str,
        raw_api_key: str,
        base_url: str | None = None,
        preferred_model: str | None = None,
        is_default: bool = False,
    ) -> AIProviderConfig:
        """Add a journal key, or replace the key of the journal's config for provider."""
        from app.ai_gateway.events import PROVIDER_CONFIG_ADDED
        from app.events import Actor, emit

        db = await self._require_db()
        base_url = await _checked_base_url(provider, base_url)
        configs = await self.list_journal_configs(journal_id)
        config = next((c for c in configs if c.provider == provider), None)
        if config is None:
            config = AIProviderConfig(
                id=uuid.uuid4(),
                journal_id=journal_id,
                provider=provider,
                encrypted_api_key=self.encrypt_key(raw_api_key),
                base_url=base_url,
                preferred_model=preferred_model,
                is_active=True,
                is_default=False,
            )
            db.add(config)
            await db.flush()
            emit(
                db,
                PROVIDER_CONFIG_ADDED,
                journal_id=journal_id,
                actor=Actor.user(actor_id),
                payload={"config_id": config.id},
            )
        else:
            config.encrypted_api_key = self.encrypt_key(raw_api_key)
            if base_url is not None:
                config.base_url = base_url
            if preferred_model is not None:
                config.preferred_model = preferred_model
            config.is_active = True
        if is_default or not any(c.is_default for c in configs if c is not config):
            await self._make_default(config)
        await db.commit()
        await db.refresh(config)
        return config

    async def set_default_journal_config(
        self, journal_id: uuid.UUID, config_id: uuid.UUID
    ) -> AIProviderConfig:
        db = await self._require_db()
        config = await self._journal_config(journal_id, config_id)
        await self._make_default(config)
        await db.commit()
        await db.refresh(config)
        return config

    async def delete_journal_config(
        self, journal_id: uuid.UUID, config_id: uuid.UUID, actor_id: uuid.UUID
    ) -> None:
        """Delete a journal key; if it was the default, the oldest other one is."""
        from app.ai_gateway.events import PROVIDER_CONFIG_REMOVED
        from app.events import Actor, emit

        db = await self._require_db()
        config = await self._journal_config(journal_id, config_id)
        was_default = config.is_default
        await db.delete(config)
        await db.flush()
        if was_default:
            rest = await self.list_journal_configs(journal_id)
            if rest:
                rest[0].is_default = True
        emit(
            db,
            PROVIDER_CONFIG_REMOVED,
            journal_id=journal_id,
            actor=Actor.user(actor_id),
            payload={"config_id": config_id},
        )
        await db.commit()

    async def test_journal_config(
        self, journal_id: uuid.UUID, config_id: uuid.UUID
    ) -> dict:
        config = await self._journal_config(journal_id, config_id)
        raw_key = self.decrypt_key(config.encrypted_api_key)
        return await _test_provider(config.provider, raw_key, config.base_url)
