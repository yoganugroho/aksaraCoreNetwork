"""
Domain Frameworks router — CRUD for evaluation criteria sets.

Endpoints:
    POST   /domain-frameworks/               — Create a framework
    GET    /domain-frameworks/               — List frameworks (user + journal)
    GET    /domain-frameworks/{id}           — Get framework with criteria
    PUT    /domain-frameworks/{id}           — Update framework
    DELETE /domain-frameworks/{id}           — Delete framework
    POST   /domain-frameworks/{id}/criteria  — Add a criterion
    DELETE /domain-frameworks/{id}/criteria/{cid} — Delete a criterion
    POST   /domain-frameworks/import         — Import framework from JSON
    GET    /domain-frameworks/{id}/export    — Export framework as JSON
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser

router = APIRouter()


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class CriterionRead(BaseModel):
    id: uuid.UUID
    label: str
    description: str | None
    severity: str
    sort_order: int

    class Config:
        from_attributes = True


class CriterionCreate(BaseModel):
    label: str = Field(..., max_length=255)
    description: str | None = Field(None, max_length=5000)
    severity: str = Field(default="major", pattern=r"^(major|minor|informational)$")
    sort_order: int = Field(default=0, ge=0)


class FrameworkRead(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    reference_standard: str | None
    created_by: uuid.UUID | None
    criteria: list[CriterionRead]
    created_at: str

    class Config:
        from_attributes = True


class FrameworkCreate(BaseModel):
    name: str = Field(..., max_length=255)
    description: str | None = Field(None, max_length=5000)
    reference_standard: str | None = Field(None, max_length=255)
    criteria: list[CriterionCreate] = Field(default_factory=list)


class FrameworkUpdate(BaseModel):
    name: str | None = Field(None, max_length=255)
    description: str | None = Field(None, max_length=5000)
    reference_standard: str | None = Field(None, max_length=255)


class FrameworkImport(BaseModel):
    """JSON import format for domain frameworks."""

    name: str
    description: str | None = None
    reference_standard: str | None = None
    criteria: list[CriterionCreate] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _get_framework_or_404(
    framework_id: uuid.UUID,
    owner_id: uuid.UUID,
    db: AsyncSession,
):
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from app.models.domain_framework import DomainFramework

    result = await db.execute(
        select(DomainFramework)
        .options(selectinload(DomainFramework.criteria))
        .where(
            DomainFramework.id == framework_id,
            DomainFramework.created_by == owner_id,
        )
    )
    fw = result.scalar_one_or_none()
    if fw is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Domain framework not found",
        )
    return fw


def _framework_to_read(fw) -> FrameworkRead:
    return FrameworkRead(
        id=fw.id,
        name=fw.name,
        description=fw.description,
        reference_standard=fw.reference_standard,
        created_by=fw.created_by,
        criteria=[
            CriterionRead(
                id=c.id,
                label=c.label,
                description=c.description,
                severity=c.severity,
                sort_order=c.sort_order,
            )
            for c in (fw.criteria or [])
        ],
        created_at=fw.created_at.isoformat(),
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/",
    status_code=status.HTTP_201_CREATED,
    response_model=FrameworkRead,
    summary="Create a domain framework",
)
async def create_framework(
    request: FrameworkCreate,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> FrameworkRead:
    from app.models.domain_framework import DomainCriterion, DomainFramework

    fw = DomainFramework(
        created_by=current_user.id,
        name=request.name,
        description=request.description,
        reference_standard=request.reference_standard,
    )
    db.add(fw)
    await db.flush()

    for i, crit in enumerate(request.criteria):
        db.add(
            DomainCriterion(
                framework_id=fw.id,
                label=crit.label,
                description=crit.description,
                severity=crit.severity,
                sort_order=crit.sort_order or i,
            )
        )

    await db.commit()
    await db.refresh(fw)

    # Reload with criteria
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    result = await db.execute(
        select(DomainFramework)
        .options(selectinload(DomainFramework.criteria))
        .where(DomainFramework.id == fw.id)
    )
    fw = result.scalar_one()
    return _framework_to_read(fw)


@router.get(
    "/",
    response_model=list[FrameworkRead],
    summary="List my domain frameworks",
)
async def list_frameworks(
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> list[FrameworkRead]:
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from app.models.domain_framework import DomainFramework

    result = await db.execute(
        select(DomainFramework)
        .options(selectinload(DomainFramework.criteria))
        .where(DomainFramework.created_by == current_user.id)
        .order_by(DomainFramework.created_at.desc())
    )
    frameworks = result.scalars().all()
    return [_framework_to_read(fw) for fw in frameworks]


@router.get(
    "/{framework_id}",
    response_model=FrameworkRead,
    summary="Get domain framework detail",
)
async def get_framework(
    framework_id: uuid.UUID,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> FrameworkRead:
    fw = await _get_framework_or_404(framework_id, current_user.id, db)
    return _framework_to_read(fw)


@router.put(
    "/{framework_id}",
    response_model=FrameworkRead,
    summary="Update a domain framework",
)
async def update_framework(
    framework_id: uuid.UUID,
    request: FrameworkUpdate,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> FrameworkRead:
    fw = await _get_framework_or_404(framework_id, current_user.id, db)

    if request.name is not None:
        fw.name = request.name
    if request.description is not None:
        fw.description = request.description
    if request.reference_standard is not None:
        fw.reference_standard = request.reference_standard

    await db.commit()
    await db.refresh(fw)
    return _framework_to_read(fw)


@router.delete(
    "/{framework_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a domain framework",
)
async def delete_framework(
    framework_id: uuid.UUID,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    fw = await _get_framework_or_404(framework_id, current_user.id, db)
    await db.delete(fw)
    await db.commit()


@router.post(
    "/{framework_id}/criteria",
    status_code=status.HTTP_201_CREATED,
    response_model=CriterionRead,
    summary="Add a criterion to a framework",
)
async def add_criterion(
    framework_id: uuid.UUID,
    request: CriterionCreate,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> CriterionRead:
    from app.models.domain_framework import DomainCriterion

    await _get_framework_or_404(framework_id, current_user.id, db)

    crit = DomainCriterion(
        framework_id=framework_id,
        label=request.label,
        description=request.description,
        severity=request.severity,
        sort_order=request.sort_order,
    )
    db.add(crit)
    await db.commit()
    await db.refresh(crit)

    return CriterionRead(
        id=crit.id,
        label=crit.label,
        description=crit.description,
        severity=crit.severity,
        sort_order=crit.sort_order,
    )


@router.delete(
    "/{framework_id}/criteria/{criterion_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a criterion",
)
async def delete_criterion(
    framework_id: uuid.UUID,
    criterion_id: uuid.UUID,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import select

    from app.models.domain_framework import DomainCriterion

    await _get_framework_or_404(framework_id, current_user.id, db)

    result = await db.execute(
        select(DomainCriterion).where(
            DomainCriterion.id == criterion_id,
            DomainCriterion.framework_id == framework_id,
        )
    )
    crit = result.scalar_one_or_none()
    if crit is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Criterion not found"
        )

    await db.delete(crit)
    await db.commit()


# ---------------------------------------------------------------------------
# Import / Export
# ---------------------------------------------------------------------------


@router.post(
    "/import",
    status_code=status.HTTP_201_CREATED,
    response_model=FrameworkRead,
    summary="Import a domain framework from JSON",
)
async def import_framework(
    request: FrameworkImport,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> FrameworkRead:
    """Import a framework definition (e.g., shared by another researcher)."""
    from app.models.domain_framework import DomainCriterion, DomainFramework

    fw = DomainFramework(
        created_by=current_user.id,
        name=request.name,
        description=request.description,
        reference_standard=request.reference_standard,
    )
    db.add(fw)
    await db.flush()

    for i, crit in enumerate(request.criteria):
        db.add(
            DomainCriterion(
                framework_id=fw.id,
                label=crit.label,
                description=crit.description,
                severity=crit.severity,
                sort_order=crit.sort_order or i,
            )
        )

    await db.commit()

    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    result = await db.execute(
        select(DomainFramework)
        .options(selectinload(DomainFramework.criteria))
        .where(DomainFramework.id == fw.id)
    )
    fw = result.scalar_one()
    return _framework_to_read(fw)


@router.get(
    "/{framework_id}/export",
    summary="Export a domain framework as JSON",
)
async def export_framework(
    framework_id: uuid.UUID,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    fw = await _get_framework_or_404(framework_id, current_user.id, db)
    return {
        "name": fw.name,
        "description": fw.description,
        "reference_standard": fw.reference_standard,
        "criteria": [
            {
                "label": c.label,
                "description": c.description,
                "severity": c.severity,
                "sort_order": c.sort_order,
            }
            for c in (fw.criteria or [])
        ],
    }
