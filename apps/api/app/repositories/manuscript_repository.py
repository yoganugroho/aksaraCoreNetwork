"""
Manuscript repository — async DB queries for manuscripts and AI jobs.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.ai_job import AIJob, AIJobStatus, AIJobType
from app.models.manuscript import Manuscript, ManuscriptStatus


class ManuscriptRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        owner_id: uuid.UUID,
        file_path: str,
        original_filename: str,
        file_size_bytes: int | None = None,
    ) -> Manuscript:
        manuscript = Manuscript(
            owner_id=owner_id,
            file_path=file_path,
            original_filename=original_filename,
            file_size_bytes=file_size_bytes,
            status=ManuscriptStatus.UPLOADED,
        )
        self.db.add(manuscript)
        await self.db.commit()
        await self.db.refresh(manuscript)
        return manuscript

    async def get_by_id(
        self, manuscript_id: uuid.UUID, load_jobs: bool = False
    ) -> Manuscript | None:
        stmt = select(Manuscript).where(Manuscript.id == manuscript_id)
        if load_jobs:
            # Not a reviewer's review-assistant jobs (SPEC-peer-review AI)
            stmt = stmt.options(
                selectinload(Manuscript.ai_jobs.and_(AIJob.assignment_id.is_(None)))
            )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_owner(
        self, owner_id: uuid.UUID, skip: int = 0, limit: int = 20
    ) -> list[Manuscript]:
        stmt = (
            select(Manuscript)
            .where(Manuscript.owner_id == owner_id)
            .order_by(Manuscript.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def update_status(
        self, manuscript_id: uuid.UUID, status: ManuscriptStatus
    ) -> Manuscript | None:
        manuscript = await self.get_by_id(manuscript_id)
        if manuscript is None:
            return None
        manuscript.status = status
        await self.db.commit()
        await self.db.refresh(manuscript)
        return manuscript

    # -----------------------------------------------------------------------
    # AI Jobs
    # -----------------------------------------------------------------------

    async def create_ai_job(
        self,
        manuscript_id: uuid.UUID,
        job_type: AIJobType,
        provider: str | None = None,
        model: str | None = None,
    ) -> AIJob:
        job = AIJob(
            manuscript_id=manuscript_id,
            job_type=job_type,
            status=AIJobStatus.PENDING,
            provider=provider,
            model=model,
        )
        self.db.add(job)
        await self.db.commit()
        await self.db.refresh(job)
        return job

    async def get_ai_job(self, job_id: uuid.UUID) -> AIJob | None:
        stmt = select(AIJob).where(AIJob.id == job_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()
