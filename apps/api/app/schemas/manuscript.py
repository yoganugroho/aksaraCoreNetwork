"""Manuscript Pydantic schemas — request/response for Phase 0 PDF upload + AI review."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.ai_job import AIJobStatus, AIJobType
from app.models.manuscript import ManuscriptStatus

# ---------------------------------------------------------------------------
# AI Job Schemas
# ---------------------------------------------------------------------------


class AIJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    manuscript_id: uuid.UUID
    job_type: AIJobType
    status: AIJobStatus
    provider: str | None = None
    model: str | None = None
    result: dict | None = None
    cost_tokens_input: int | None = None
    cost_tokens_output: int | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Manuscript Schemas
# ---------------------------------------------------------------------------


class ManuscriptRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    owner_id: uuid.UUID
    title: str | None = None
    abstract: str | None = None
    keywords: list[str] | None = None
    authors: list[dict] | None = None
    original_filename: str
    file_size_bytes: int | None = None
    status: ManuscriptStatus
    created_at: datetime
    updated_at: datetime


class ManuscriptUpdate(BaseModel):
    title: str | None = None
    abstract: str | None = None
    keywords: list[str] | None = None
    authors: list[dict] | None = None


class ManuscriptDetail(ManuscriptRead):
    """Full manuscript view including AI jobs and download URL."""

    ai_jobs: list[AIJobRead] = Field(default_factory=list)
    download_url: str | None = None  # Presigned S3 URL (short-lived)


class ManuscriptList(BaseModel):
    """Paginated list response."""

    items: list[ManuscriptRead]
    total: int
    skip: int
    limit: int


# ---------------------------------------------------------------------------
# Review Request Schema
# ---------------------------------------------------------------------------


class StartReviewRequest(BaseModel):
    """
    Request to start an AI review job.
    If no provider/model specified, uses the user's default BYOK config.
    """

    provider: str | None = Field(
        default=None,
        description="AI provider: openai | anthropic | google | openrouter | ollama",
        examples=["openai"],
    )
    model: str | None = Field(
        default=None,
        description="Model to use for review",
        examples=["gpt-4o"],
    )
    guideline_text: str | None = Field(
        default=None,
        max_length=10000,
        description="Optional reviewer guideline to shape the AI review prompt",
    )
    journal_id: uuid.UUID | None = Field(
        default=None,
        description="Optional journal ID to include journal scope and guidelines as context",
    )
    framework_id: uuid.UUID | None = Field(
        default=None,
        description="Optional domain framework of yours, for the Domain Expert agent. "
        "Personal manuscripts only",
    )
