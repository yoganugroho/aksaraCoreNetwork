"""
Review Actions router — HITL comment management and reviewer memory.

Endpoints:
    GET    /review-actions/{manuscript_id}          — List comments for a manuscript
    PATCH  /review-actions/{comment_id}             — Update comment status (accept/reject/edit)
    POST   /review-actions/{manuscript_id}/export   — Export review in requested format

Reviewer Memory:
    GET    /review-actions/memory                   — Get reviewer memory entries
    POST   /review-actions/memory                   — Add memory entry
    DELETE /review-actions/memory/{memory_id}       — Delete memory entry
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser

router = APIRouter()


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class ReviewCommentRead(BaseModel):
    id: uuid.UUID
    manuscript_id: uuid.UUID
    job_id: uuid.UUID | None
    agent_name: str | None
    comment_type: str
    section: str | None
    content: str
    evidence_quote: str | None
    severity: str | None
    is_actionable: bool
    status: str
    reviewer_note: str | None
    created_at: str

    class Config:
        from_attributes = True


class UpdateCommentRequest(BaseModel):
    status: Literal["pending", "accepted", "rejected", "edited"] | None = None
    reviewer_note: str | None = Field(None, max_length=2000)
    content: str | None = Field(None, max_length=10000)  # Allow editing content


class ReviewerMemoryRead(BaseModel):
    id: uuid.UUID
    memory_type: str
    content: str
    tags: list[str] | None
    importance: int
    created_at: str

    class Config:
        from_attributes = True


class CreateMemoryRequest(BaseModel):
    memory_type: str = Field(..., max_length=50)
    content: str = Field(..., max_length=5000)
    tags: list[str] | None = None
    importance: int = Field(default=5, ge=1, le=10)


# ---------------------------------------------------------------------------
# Comment endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/comments/{manuscript_id}",
    response_model=list[ReviewCommentRead],
    summary="List all review comments for a manuscript",
)
async def list_manuscript_comments(
    manuscript_id: uuid.UUID,
    current_user: CurrentUser,
    agent_name: str | None = Query(None, description="Filter by agent name"),
    comment_type: str | None = Query(
        None, description="Filter by type: major|minor|suggestion|strength"
    ),
    review_status: str | None = Query(
        None, alias="status", description="Filter by status: pending|accepted|rejected"
    ),
    db: AsyncSession = Depends(get_db),
) -> list[ReviewCommentRead]:
    from sqlalchemy import select

    from app.models.manuscript import Manuscript
    from app.models.review_comment import ReviewComment

    # Verify ownership
    ms_result = await db.execute(
        select(Manuscript).where(
            Manuscript.id == manuscript_id,
            Manuscript.owner_id == current_user.id,
        )
    )
    if ms_result.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Manuscript not found"
        )

    # A reviewer's assistant comments are theirs alone (SPEC-peer-review AI)
    query = select(ReviewComment).where(
        ReviewComment.manuscript_id == manuscript_id,
        ReviewComment.assignment_id.is_(None),
    )
    if agent_name:
        query = query.where(ReviewComment.agent_name == agent_name)
    if comment_type:
        query = query.where(ReviewComment.comment_type == comment_type)
    if review_status:
        query = query.where(ReviewComment.status == review_status)

    query = query.order_by(ReviewComment.created_at.asc())
    result = await db.execute(query)
    comments = result.scalars().all()

    return [
        ReviewCommentRead(
            id=c.id,
            manuscript_id=c.manuscript_id,
            job_id=c.job_id,
            agent_name=c.agent_name,
            comment_type=c.comment_type,
            section=c.section,
            content=c.content,
            evidence_quote=c.evidence_quote,
            severity=c.severity,
            is_actionable=c.is_actionable,
            status=c.status,
            reviewer_note=c.reviewer_note,
            created_at=c.created_at.isoformat(),
        )
        for c in comments
    ]


@router.patch(
    "/comments/{comment_id}",
    response_model=ReviewCommentRead,
    summary="Accept, reject, or edit a review comment (HITL)",
)
async def update_comment(
    comment_id: uuid.UUID,
    request: UpdateCommentRequest,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ReviewCommentRead:
    from sqlalchemy import select

    from app.models.manuscript import Manuscript
    from app.models.review_comment import ReviewComment
    from app.services.review_agents.prompt_injection_guard import sanitize_user_comment

    # Load comment and verify ownership via manuscript
    result = await db.execute(
        select(ReviewComment).where(ReviewComment.id == comment_id)
    )
    comment = result.scalar_one_or_none()
    if comment is None or comment.assignment_id is not None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found"
        )

    ms_result = await db.execute(
        select(Manuscript).where(
            Manuscript.id == comment.manuscript_id,
            Manuscript.owner_id == current_user.id,
        )
    )
    if ms_result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    if request.status is not None:
        comment.status = request.status
    if request.reviewer_note is not None:
        comment.reviewer_note = sanitize_user_comment(request.reviewer_note)
    if request.content is not None:
        comment.content = sanitize_user_comment(request.content)

    await db.commit()
    await db.refresh(comment)

    return ReviewCommentRead(
        id=comment.id,
        manuscript_id=comment.manuscript_id,
        job_id=comment.job_id,
        agent_name=comment.agent_name,
        comment_type=comment.comment_type,
        section=comment.section,
        content=comment.content,
        evidence_quote=comment.evidence_quote,
        severity=comment.severity,
        is_actionable=comment.is_actionable,
        status=comment.status,
        reviewer_note=comment.reviewer_note,
        created_at=comment.created_at.isoformat(),
    )


# ---------------------------------------------------------------------------
# Reviewer Memory endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/memory",
    response_model=list[ReviewerMemoryRead],
    summary="Get reviewer memory entries",
)
async def list_memory(
    current_user: CurrentUser,
    memory_type: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
) -> list[ReviewerMemoryRead]:
    from sqlalchemy import select

    from app.models.reviewer_memory import ReviewerMemory

    query = select(ReviewerMemory).where(ReviewerMemory.user_id == current_user.id)
    if memory_type:
        query = query.where(ReviewerMemory.memory_type == memory_type)
    query = query.order_by(
        ReviewerMemory.importance.desc(), ReviewerMemory.created_at.desc()
    )

    result = await db.execute(query)
    memories = result.scalars().all()

    return [
        ReviewerMemoryRead(
            id=m.id,
            memory_type=m.memory_type,
            content=m.content,
            tags=m.tags,
            importance=m.importance,
            created_at=m.created_at.isoformat(),
        )
        for m in memories
    ]


@router.post(
    "/memory",
    status_code=status.HTTP_201_CREATED,
    response_model=ReviewerMemoryRead,
    summary="Add a reviewer memory entry",
)
async def create_memory(
    request: CreateMemoryRequest,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> ReviewerMemoryRead:
    from app.models.reviewer_memory import ReviewerMemory
    from app.services.review_agents.prompt_injection_guard import sanitize_user_comment

    memory = ReviewerMemory(
        # New columns
        user_id=current_user.id,
        memory_type=request.memory_type,
        content=sanitize_user_comment(request.content),
        tags=request.tags,
        importance=request.importance,
        # Original required columns
        reviewer_id=current_user.id,
        pattern_type=request.memory_type,
        pattern_value=sanitize_user_comment(request.content),
    )
    db.add(memory)
    await db.commit()
    await db.refresh(memory)

    return ReviewerMemoryRead(
        id=memory.id,
        memory_type=memory.memory_type,
        content=memory.content,
        tags=memory.tags,
        importance=memory.importance,
        created_at=memory.created_at.isoformat(),
    )


@router.delete(
    "/memory/{memory_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a reviewer memory entry",
)
async def delete_memory(
    memory_id: uuid.UUID,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import select

    from app.models.reviewer_memory import ReviewerMemory

    result = await db.execute(
        select(ReviewerMemory).where(
            ReviewerMemory.id == memory_id,
            ReviewerMemory.user_id == current_user.id,
        )
    )
    memory = result.scalar_one_or_none()
    if memory is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Memory entry not found"
        )

    await db.delete(memory)
    await db.commit()


# ---------------------------------------------------------------------------
# Export endpoint
# ---------------------------------------------------------------------------


@router.post(
    "/export/{manuscript_id}",
    summary="Export review in DOCX, PDF, Markdown, or JSON format",
)
async def export_review(
    manuscript_id: uuid.UUID,
    current_user: CurrentUser,
    format: Literal["docx", "pdf", "markdown", "json"] = "docx",
    db: AsyncSession = Depends(get_db),
):
    from fastapi.responses import Response
    from sqlalchemy import select

    from app.models.ai_job import AIJob, AIJobStatus
    from app.models.manuscript import Manuscript
    from app.models.review_comment import ReviewComment
    from app.services.export_service import (
        export_review_docx,
        export_review_json,
        export_review_markdown,
        export_review_pdf,
    )

    # Get manuscript with ownership check
    ms_result = await db.execute(
        select(Manuscript).where(
            Manuscript.id == manuscript_id,
            Manuscript.owner_id == current_user.id,
        )
    )
    manuscript = ms_result.scalar_one_or_none()
    if manuscript is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Manuscript not found"
        )

    # Get latest successful AI job result
    job_result = await db.execute(
        select(AIJob)
        .where(
            AIJob.manuscript_id == manuscript_id,
            AIJob.status == AIJobStatus.SUCCESS,
            AIJob.assignment_id.is_(None),
        )
        .order_by(AIJob.created_at.desc())
        .limit(1)
    )
    job = job_result.scalar_one_or_none()
    if job is None or not job.result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No completed review found for this manuscript",
        )

    # Get comments
    comments_result = await db.execute(
        select(ReviewComment)
        .where(
            ReviewComment.manuscript_id == manuscript_id,
            ReviewComment.assignment_id.is_(None),
        )
        .order_by(ReviewComment.created_at.asc())
    )
    comments = [
        {
            "agent_name": c.agent_name or c.agent_source,
            "comment_type": c.comment_type,
            "section": c.section or c.evidence_section,
            "content": c.content or c.comment_text,
            "severity": c.severity,
            "status": c.status,
        }
        for c in comments_result.scalars().all()
    ]

    title = manuscript.title or "Untitled"

    if format == "docx":
        docx_bytes = export_review_docx(title, job.result, comments)
        return Response(
            content=docx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={
                "Content-Disposition": f'attachment; filename="review_{manuscript_id}.docx"'
            },
        )
    elif format == "pdf":
        pdf_bytes = export_review_pdf(title, job.result, comments)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="review_{manuscript_id}.pdf"'
            },
        )
    elif format == "markdown":
        md_text = export_review_markdown(title, job.result, comments)
        return Response(
            content=md_text.encode("utf-8"),
            media_type="text/markdown",
            headers={
                "Content-Disposition": f'attachment; filename="review_{manuscript_id}.md"'
            },
        )
    else:
        json_text = export_review_json(title, job.result, comments)
        return Response(
            content=json_text.encode("utf-8"),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="review_{manuscript_id}.json"'
            },
        )
