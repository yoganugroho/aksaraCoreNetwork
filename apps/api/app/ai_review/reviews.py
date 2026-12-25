"""
A Review Run from start to finish: `start_review` queues it, for the owner or
for a reviewer, and `run_review` is the worker's part.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.ai_gateway import gateway
from app.ai_review import pipeline, progress, text
from app.ai_review.base import AgentResult
from app.ai_review.jobs import owner_gateway_fields, resolve_key, run_job
from app.models.ai_job import AIJob, AIJobStatus, AIJobType
from app.models.manuscript import Manuscript, ManuscriptStatus
from app.models.manuscript_section import ManuscriptSection
from app.models.review_comment import ReviewComment
from app.services.storage_service import StorageService
from app.services.task_queue import enqueue

logger = logging.getLogger(__name__)


def _owner_fields(
    owner_id: uuid.UUID, manuscript_id: uuid.UUID, journal_id: uuid.UUID | None
) -> dict[str, Any]:
    return owner_gateway_fields(
        owner_id,
        manuscript_id,
        journal_id,
        personal="PERSONAL_REVIEW",
        journal="REVIEW_ASSISTANT",
    )


async def start_review(
    db: AsyncSession,
    m: Manuscript,
    file_path: str,
    *,
    provider: str | None = None,
    model: str | None = None,
    guideline_text: str | None = None,
    framework_text: str | None = None,
    assignment_id: uuid.UUID | None = None,
    reviewer_fields: dict[str, Any] | None = None,
) -> AIJob:
    """
    Check the AI policy (a refusal is a 403; the worker checks again), then
    save the job and queue it. Commits.

    A reviewer's run has `assignment_id` and its gateway context in
    `reviewer_fields`. Without them it is the owner's, and the manuscript
    becomes PROCESSING.
    """
    fields = reviewer_fields or _owner_fields(m.owner_id, m.id, m.journal_id)
    await run_in_threadpool(lambda: gateway.check(**fields))

    job = AIJob(
        manuscript_id=m.id,
        job_type=AIJobType.FULL_REVIEW,
        status=AIJobStatus.PENDING,
        provider=provider,
        model=model,
        assignment_id=assignment_id,
    )
    db.add(job)
    await db.flush()  # its id
    if assignment_id is None:
        m.status = ManuscriptStatus.PROCESSING

    from app.workers.ai_tasks import run_full_review

    input_file_id = fields.get("input_file_id")
    enqueue(
        db,
        run_full_review,
        str(job.id),
        str(m.id),
        file_path,
        provider,
        model,
        guideline_text,
        str(m.owner_id),
        str(assignment_id) if assignment_id else None,
        str(input_file_id) if input_file_id else None,
        framework_text,
    )
    await db.commit()
    return job


def run_review(
    job_id: str,
    manuscript_id: str,
    file_path: str,
    provider: str | None,
    model: str | None,
    guideline_text: str | None,
    owner_id: str,
    assignment_id: str | None = None,
    input_file_id: str | None = None,
    framework_text: str | None = None,
    *,
    last_try: bool,
) -> dict[str, Any]:
    """
    Read the file, run the agents, store their comments and the result.

    With `assignment_id`, it is a reviewer's review assistant (SPEC-peer-review
    AI): audience REVIEWER, the reviewer as requester, `input_file_id` (the
    round's review copy) as the only input, comments on the assignment, and
    the manuscript itself left untouched.
    """
    manuscript_uuid = uuid.UUID(manuscript_id)
    file_uuid = uuid.UUID(input_file_id) if input_file_id else None
    assignment_uuid = uuid.UUID(assignment_id) if assignment_id else None

    def work(db: Session, job: AIJob) -> dict[str, Any]:
        manuscript = db.get(Manuscript, manuscript_uuid)
        if assignment_uuid:
            # peer_review starts its runs through this module
            from app.peer_review.assistant import gateway_fields_sync

            fields = gateway_fields_sync(db, assignment_uuid, file_uuid)
        else:
            fields = _owner_fields(
                uuid.UUID(owner_id),
                manuscript_uuid,
                manuscript.journal_id if manuscript else None,
            )
        # Every AI call of this job goes through the gateway on the
        # requester's behalf (SPEC-ai-gateway R1), recorded against the job.
        with gateway.context(job_id=job.id, **fields):
            # First, so a refused run reads no file
            key = resolve_key(provider, model)

            logger.info(f"[{job_id}] Downloading file: {file_path}")
            data = StorageService().download_to_bytes(file_path)
            logger.info(f"[{job_id}] Extracting text ({len(data)} bytes)")
            sections = text.extract_text(data, file_path)
            _save_sections(db, manuscript_uuid, sections, file_uuid)

            logger.info(f"[{job_id}] Starting review via {key.provider}/{key.model}")
            result, agent_results = pipeline.run_agents(
                db,
                job_id,
                manuscript_id,
                sections,
                key,
                owner_id,
                guideline_text,
                framework_text,
            )
        result["_provider"] = key.provider
        result["_model"] = key.model
        _store_comments(db, manuscript_uuid, job.id, agent_results, assignment_uuid)

        job.status = AIJobStatus.SUCCESS
        job.result = result
        job.provider = key.provider
        job.model = key.model
        # A reviewer's drafts never change the manuscript
        if manuscript and not assignment_uuid:
            if not manuscript.title and result.get("title"):
                manuscript.title = result["title"][:500]
            manuscript.status = ManuscriptStatus.REVIEWED
        db.commit()

        progress.publish(
            job_id,
            "review_complete",
            {
                "recommendation": result.get("recommendation"),
                "overall_score": result.get("scores", {}).get("overall"),
            },
        )
        logger.info(f"[{job_id}] Review complete: {result.get('recommendation')}")
        return result

    return run_job(
        job_id,
        work,
        last_try=last_try,
        failed_event="review_failed",
        manuscript_id=None if assignment_id else manuscript_id,
    )


def _save_sections(
    db: Session,
    manuscript_id: uuid.UUID,
    sections: dict[str, str],
    file_id: uuid.UUID | None = None,
) -> None:
    """Persist extracted sections to manuscript_sections table, per file:
    a review copy's sections never mix with the original's (leak path 6)."""
    # Delete existing sections of this file (idempotent re-run)
    db.query(ManuscriptSection).filter(
        ManuscriptSection.manuscript_id == manuscript_id,
        ManuscriptSection.file_id == file_id
        if file_id
        else ManuscriptSection.file_id.is_(None),
    ).delete()

    section_order = [
        "abstract",
        "introduction",
        "methodology",
        "results",
        "discussion",
        "conclusion",
        "references",
    ]
    for section_type in section_order:
        body = sections.get(section_type, "").strip()
        if body:
            words = len(body.split())
            db.add(
                ManuscriptSection(
                    manuscript_id=manuscript_id,
                    file_id=file_id,
                    type=section_type,
                    text=body,
                    word_count=words,
                    detection_confidence=0.8,  # heuristic; Phase 3 will use LLM classifier
                )
            )

    db.commit()
    logger.info(f"Saved {len(section_order)} sections for manuscript {manuscript_id}")


def _store_comments(
    db: Session,
    manuscript_id: uuid.UUID,
    job_id: uuid.UUID,
    agent_results: list[AgentResult],
    assignment_id: uuid.UUID | None = None,
) -> None:
    """Persist all agent comments as ReviewComment rows."""
    # Delete existing comments for this job (idempotent re-run)
    db.query(ReviewComment).filter(ReviewComment.job_id == job_id).delete()

    for agent_result in agent_results:
        for comment in agent_result.comments:
            db.add(
                ReviewComment(
                    manuscript_id=manuscript_id,
                    assignment_id=assignment_id,
                    # New columns
                    job_id=job_id,
                    agent_name=agent_result.agent_name,
                    comment_type=comment.comment_type,
                    section=comment.section,
                    content=comment.content,
                    evidence_quote=comment.evidence_quote,
                    is_actionable=comment.actionable,
                    # Original columns
                    agent_source=agent_result.agent_name,
                    comment_text=comment.content or "",
                    evidence_quotation=comment.evidence_quote,
                    severity=comment.severity,
                    status="pending",
                )
            )
    db.commit()
