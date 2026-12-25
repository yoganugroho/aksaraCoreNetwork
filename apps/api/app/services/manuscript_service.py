"""
Manuscript service — orchestrates upload, storage, and AI job dispatch.
Routes call this; this calls repositories and storage service.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from starlette.concurrency import run_in_threadpool

from app.ai_gateway import gateway
from app.ai_review.jobs import owner_gateway_fields
from app.ai_review.reviews import start_review
from app.core.errors import problem
from app.files import types as file_types
from app.files.service import FileService, check_upload
from app.models.ai_job import AIJobType
from app.models.domain_framework import DomainFramework
from app.models.file import FileComponent, FileStage
from app.models.manuscript import Manuscript, ManuscriptStatus
from app.repositories.manuscript_repository import ManuscriptRepository
from app.schemas.manuscript import (
    ManuscriptDetail,
    ManuscriptList,
    ManuscriptRead,
    StartReviewRequest,
)
from app.services.storage_service import StorageService
from app.services.task_queue import enqueue


class ManuscriptService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = ManuscriptRepository(db)
        self.storage = StorageService()

    # -----------------------------------------------------------------------
    # Upload
    # -----------------------------------------------------------------------

    async def upload(
        self, owner_id: uuid.UUID, data: bytes, original_filename: str
    ) -> ManuscriptRead:
        """
        Personal mode: create a manuscript with version 1 and its SUBMISSION
        file, through the file service (type and size checks, storage, event).
        The Phase 0 columns are still filled. Returns status=UPLOADED.
        """
        # The personal AI review reads PDFs only. Checked before anything is
        # written, so a refused file leaves no rows.
        pdf_only = frozenset({file_types.PDF})
        check_upload(FileStage.SUBMISSION, data, pdf_only)
        manuscript = Manuscript(
            id=uuid.uuid4(),
            owner_id=owner_id,
            file_path="",  # the file's key, set below
            original_filename=original_filename,
            file_size_bytes=len(data),
            status=ManuscriptStatus.UPLOADED,
        )
        self.db.add(manuscript)
        await self.db.flush()
        files = FileService(self.db)
        version = await files.create_version(manuscript, 1)
        file = await files.add_file(
            manuscript=manuscript,
            version=version,
            stage=FileStage.SUBMISSION,
            component=FileComponent.MANUSCRIPT,
            data=data,
            original_filename=original_filename,
            uploaded_by=owner_id,
            only_media_types=pdf_only,
        )
        manuscript.file_path = file.storage_key
        await self.db.commit()
        await self.db.refresh(manuscript)

        return ManuscriptRead.model_validate(manuscript)

    # -----------------------------------------------------------------------
    # List / Get
    # -----------------------------------------------------------------------

    async def list_my_manuscripts(
        self, owner_id: uuid.UUID, skip: int = 0, limit: int = 20
    ) -> ManuscriptList:
        manuscripts = await self.repo.get_by_owner(owner_id, skip=skip, limit=limit)
        return ManuscriptList(
            items=[ManuscriptRead.model_validate(m) for m in manuscripts],
            total=len(manuscripts),
            skip=skip,
            limit=limit,
        )

    async def get_manuscript_detail(
        self, owner_id: uuid.UUID, manuscript_id: uuid.UUID
    ) -> ManuscriptDetail:
        manuscript = await self.repo.get_by_id(manuscript_id, load_jobs=True)
        if manuscript is None or manuscript.owner_id != owner_id:
            raise problem(
                404,
                "not-found",
                "Manuscript Not Found",
                f"Manuscript {manuscript_id} not found.",
            )

        # Generate a 1-hour presigned download URL
        download_url = self.storage.get_presigned_url(
            manuscript.file_path, expires_in=3600
        )

        detail = ManuscriptDetail.model_validate(manuscript)
        detail.download_url = download_url
        return detail

    # -----------------------------------------------------------------------
    # AI Review
    # -----------------------------------------------------------------------

    async def start_review(
        self,
        owner_id: uuid.UUID,
        manuscript_id: uuid.UUID,
        request: StartReviewRequest,
    ) -> dict:
        """
        Queue an AI review job for a manuscript.

        Returns a dict with job_id for polling.
        The actual AI work is done by the Celery worker.
        """

        from app.repositories.journal_repository import JournalRepository

        manuscript = await self.repo.get_by_id(manuscript_id)
        if manuscript is None or manuscript.owner_id != owner_id:
            raise problem(
                404,
                "not-found",
                "Manuscript Not Found",
                f"Manuscript {manuscript_id} not found.",
            )

        # Locked until the job is saved, so two clicks can't start two reviews
        await self.db.refresh(manuscript, with_for_update=True)
        if manuscript.status == ManuscriptStatus.PROCESSING:
            raise problem(
                409,
                "conflict",
                "Review Already Running",
                "An AI review is already in progress for this manuscript.",
            )

        # Inject journal specs if requested
        guideline_text = request.guideline_text or ""
        if getattr(request, "journal_id", None):
            journal_repo = JournalRepository(self.db)
            journal = await journal_repo.get_by_id(request.journal_id)
            if journal:
                journal_context = (
                    f"\n\n--- JOURNAL CONTEXT ---\nJournal Name: {journal.name}\n"
                )
                if journal.scope:
                    journal_context += f"Scope: {journal.scope}\n"
                if journal.review_guidelines:
                    journal_context += (
                        f"Review Guidelines: {journal.review_guidelines}\n"
                    )

                guideline_text += journal_context

        framework_text = None
        if request.framework_id is not None:
            if manuscript.journal_id is not None:
                raise problem(
                    422,
                    "validation",
                    "Personal Reviews Only",
                    "A domain framework can only be used on your own manuscripts",
                )
            framework_text = await self._framework_text(owner_id, request.framework_id)

        job = await start_review(
            self.db,
            manuscript,
            manuscript.file_path,
            provider=request.provider,
            model=request.model,
            guideline_text=guideline_text,
            framework_text=framework_text,
        )

        return {
            "job_id": str(job.id),
            "manuscript_id": str(manuscript_id),
            "status": "queued",
            "message": "AI review queued. Poll GET /manuscripts/{id} to check status.",
        }

    async def _framework_text(
        self, owner_id: uuid.UUID, framework_id: uuid.UUID
    ) -> str:
        """The user's framework and its criteria, for the Domain Expert."""
        framework = await self.db.scalar(
            select(DomainFramework)
            .options(selectinload(DomainFramework.criteria))
            .where(
                DomainFramework.id == framework_id,
                DomainFramework.created_by == owner_id,
            )
        )
        if framework is None:
            raise problem(
                404, "not-found", "Framework Not Found", "No such domain framework"
            )
        name = framework.name
        if framework.reference_standard:
            name += f" ({framework.reference_standard})"
        criteria = [
            f"- [{c.severity}] {c.label}"
            + (f": {c.description}" if c.description else "")
            for c in framework.criteria
        ]
        return "\n".join(filter(None, [name, framework.description, *criteria]))

    # -----------------------------------------------------------------------
    # Metadata Extraction
    # -----------------------------------------------------------------------

    async def start_extract_metadata(
        self,
        owner_id: uuid.UUID,
        manuscript_id: uuid.UUID,
    ) -> dict:
        from fastapi import HTTPException, status

        manuscript = await self.repo.get_by_id(manuscript_id)
        if manuscript is None or manuscript.owner_id != owner_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Manuscript not found.",
            )

        # Refuse before queueing (SPEC-ai-gateway R2); the task checks again
        fields = owner_gateway_fields(
            manuscript.owner_id,
            manuscript.id,
            manuscript.journal_id,
            personal="METADATA_EXTRACTION",
            journal="METADATA_EXTRACTION",
        )
        await run_in_threadpool(lambda: gateway.check(**fields))

        job = await self.repo.create_ai_job(
            manuscript_id=manuscript_id,
            job_type=AIJobType.METADATA_EXTRACT,
            provider=None,  # Uses default
            model=None,  # Uses default
        )

        from app.workers.ai_tasks import extract_metadata

        enqueue(
            self.db,
            extract_metadata,
            str(job.id),
            str(manuscript_id),
            manuscript.file_path,
            None,
            None,
            str(owner_id),
        )
        await self.db.commit()

        return {
            "job_id": str(job.id),
            "manuscript_id": str(manuscript_id),
            "status": "queued",
        }

    async def update_manuscript(
        self,
        owner_id: uuid.UUID,
        manuscript_id: uuid.UUID,
        update_data: dict,
    ) -> ManuscriptRead:
        from fastapi import HTTPException, status

        manuscript = await self.repo.get_by_id(manuscript_id)
        if manuscript is None or manuscript.owner_id != owner_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Manuscript not found.",
            )

        if "title" in update_data:
            manuscript.title = update_data["title"]
        if "abstract" in update_data:
            manuscript.abstract = update_data["abstract"]
        if "keywords" in update_data:
            manuscript.keywords = update_data["keywords"]
        if "authors" in update_data:
            manuscript.authors = update_data["authors"]

        await self.db.commit()
        await self.db.refresh(manuscript)

        return ManuscriptRead.model_validate(manuscript)
