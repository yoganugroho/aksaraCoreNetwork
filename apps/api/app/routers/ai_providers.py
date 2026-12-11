"""
AI Provider router — BYOK vault endpoints.

Endpoints:
    GET    /ai-providers/            — List configured providers (keys masked)
    POST   /ai-providers/            — Add/update an AI provider API key
    DELETE /ai-providers/{id}        — Remove a provider config
    POST   /ai-providers/{id}/test   — Test an API key (live ping to provider)
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import CurrentUser
from app.demo.guards import demo_byok_disabled, is_demo_user
from app.schemas.ai_provider import (
    AIProviderConfigCreate,
    AIProviderConfigList,
    AIProviderConfigRead,
)
from app.services.ai_provider_service import AIProviderService

router = APIRouter()


@router.get(
    "/",
    response_model=AIProviderConfigList,
    summary="List configured AI providers (keys masked)",
)
async def list_providers(
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> AIProviderConfigList:
    service = AIProviderService(db)
    configs = await service.list_configs(current_user.id)
    return AIProviderConfigList(
        items=[AIProviderConfigRead.model_validate(c) for c in configs],
        ai_enabled=settings.feature_ai_reviewer,
    )


@router.post(
    "/",
    response_model=AIProviderConfigRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add or update an AI provider API key (BYOK vault)",
)
async def upsert_provider(
    payload: AIProviderConfigCreate,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> AIProviderConfigRead:
    """
    Store an AI provider API key (encrypted at rest with AES-256).

    - If a config for this provider already exists, it is updated.
    - The raw API key is NEVER returned in any response.
    """
    if is_demo_user(current_user.id):
        raise demo_byok_disabled()
    service = AIProviderService(db)
    config = await service.create_config(
        owner_id=current_user.id,
        provider=payload.provider,
        raw_api_key=payload.api_key,
        base_url=payload.base_url,
        preferred_model=payload.preferred_model,
    )
    return AIProviderConfigRead.model_validate(config)


@router.delete(
    "/{config_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    summary="Remove an AI provider config",
)
async def delete_provider(
    config_id: uuid.UUID,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> None:
    service = AIProviderService(db)
    await service.delete_config(current_user.id, config_id)


@router.post(
    "/{config_id}/test",
    summary="Test an AI provider API key (live ping)",
)
async def test_provider(
    config_id: uuid.UUID,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """
    Make a minimal API call to verify the stored key is valid.
    Returns {"status": "ok"} on success, or {"status": "error", "detail": "..."} on failure.
    """
    service = AIProviderService(db)
    return await service.test_config(current_user.id, config_id)
