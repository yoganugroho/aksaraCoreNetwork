"""
A journal's AI provider keys (SPEC-ai-gateway R3): the journal's manager and
super admins only. Work on the journal's manuscripts uses the default key.

    GET    /journals/{journal_id}/ai-providers               list (never the key)
    POST   /journals/{journal_id}/ai-providers               add, or replace a provider's key
    DELETE /journals/{journal_id}/ai-providers/{id}          remove
    POST   /journals/{journal_id}/ai-providers/{id}/test     ping the provider
    POST   /journals/{journal_id}/ai-providers/{id}/default  make it the default
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import JournalAccess, require_journal_role
from app.demo.guards import demo_byok_disabled, is_demo_journal
from app.models.ai_provider_config import AIProviderConfig
from app.models.journal_membership import RoleEnum
from app.schemas.ai_provider import (
    JournalAIProviderConfigCreate,
    JournalAIProviderConfigList,
    JournalAIProviderConfigRead,
)
from app.services.ai_provider_service import AIProviderService

router = APIRouter(prefix="/journals/{journal_id}/ai-providers", tags=["ai-providers"])

Manager = Annotated[
    JournalAccess, Depends(require_journal_role(RoleEnum.JOURNAL_MANAGER))
]


def _read(
    service: AIProviderService, c: AIProviderConfig
) -> JournalAIProviderConfigRead:
    return JournalAIProviderConfigRead(
        id=c.id,
        provider=c.provider,
        base_url=c.base_url,
        preferred_model=c.preferred_model,
        is_active=c.is_active,
        is_default=c.is_default,
        key_last4=service.key_last4(c),
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


@router.get("", response_model=JournalAIProviderConfigList)
async def list_journal_providers(
    access: Manager, db: AsyncSession = Depends(get_db)
) -> JournalAIProviderConfigList:
    service = AIProviderService(db)
    configs = await service.list_journal_configs(access.journal.id)
    return JournalAIProviderConfigList(items=[_read(service, c) for c in configs])


@router.post(
    "", response_model=JournalAIProviderConfigRead, status_code=status.HTTP_201_CREATED
)
async def add_journal_provider(
    payload: JournalAIProviderConfigCreate,
    access: Manager,
    db: AsyncSession = Depends(get_db),
) -> JournalAIProviderConfigRead:
    if is_demo_journal(access.journal.id):
        raise demo_byok_disabled()
    service = AIProviderService(db)
    config = await service.create_journal_config(
        journal_id=access.journal.id,
        actor_id=access.user.id,
        provider=payload.provider,
        raw_api_key=payload.api_key,
        base_url=payload.base_url,
        preferred_model=payload.preferred_model,
        is_default=payload.is_default,
    )
    return _read(service, config)


@router.delete(
    "/{config_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None
)
async def delete_journal_provider(
    config_id: uuid.UUID, access: Manager, db: AsyncSession = Depends(get_db)
) -> None:
    await AIProviderService(db).delete_journal_config(
        access.journal.id, config_id, access.user.id
    )


@router.post("/{config_id}/test")
async def test_journal_provider(
    config_id: uuid.UUID, access: Manager, db: AsyncSession = Depends(get_db)
) -> dict:
    """Ping the provider with the stored key. Sends no content; no ledger row."""
    return await AIProviderService(db).test_journal_config(access.journal.id, config_id)


@router.post("/{config_id}/default", response_model=JournalAIProviderConfigRead)
async def make_default_journal_provider(
    config_id: uuid.UUID, access: Manager, db: AsyncSession = Depends(get_db)
) -> JournalAIProviderConfigRead:
    service = AIProviderService(db)
    config = await service.set_default_journal_config(access.journal.id, config_id)
    return _read(service, config)
