"""
AI ledger responses (SPEC-ai-gateway R4). Each view has its own schema, an
allowlist. The author's view has no requester and no output, so a reviewer
who used an assistant stays anonymous. No view carries the output: a list
is for accounting, not for reading drafts.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.models.ai_job import AIJobStatus, AIJobType
from app.models.ai_run import AIRunStatus, Audience, Disposition, KeySource
from app.models.domain_event import ActorType


class AIRunRead(BaseModel):
    """Staff view of a journal's runs, and a user's view of their own."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    assistant: str
    journal_id: uuid.UUID | None
    manuscript_id: uuid.UUID | None
    version_id: uuid.UUID | None
    input_file_id: uuid.UUID | None
    input_review_ids: list[str] | None
    audience: Audience
    requester_type: ActorType
    requester_id: uuid.UUID | None
    job_id: uuid.UUID | None
    provider: str | None
    model: str | None
    key_source: KeySource | None
    prompt_template_id: str | None
    prompt_template_version: int | None
    input_hash: str | None
    status: AIRunStatus
    reason: str | None
    tokens_in: int | None
    tokens_out: int | None
    cost_usd: Decimal | None
    latency_ms: int | None
    disposition: Disposition
    disposition_by: uuid.UUID | None
    disposition_at: datetime | None


class AIRunAuthorRead(BaseModel):
    """The author's view: what ran, when, where. Nothing else."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    assistant: str
    created_at: datetime
    provider: str | None
    model: str | None
    status: AIRunStatus


class MonthlyTotal(BaseModel):
    month: str  # YYYY-MM, UTC
    assistant: str
    runs: int
    tokens_in: int
    tokens_out: int
    # Sum of the known costs; runs_without_cost counts models the price
    # table doesn't know
    cost_usd: Decimal
    runs_without_cost: int


class JournalAIRunPage(BaseModel):
    items: list[AIRunRead]
    # Pass as `before` for the next page; None on the last page
    next_cursor: uuid.UUID | None
    # Over every row matching the filters, not only this page
    totals: list[MonthlyTotal]


class AuthorAIRunPage(BaseModel):
    items: list[AIRunAuthorRead]
    next_cursor: uuid.UUID | None


class PreLedgerJob(BaseModel):
    """A personal job from before the ledger, listed from ai_jobs as it is."""

    job_id: uuid.UUID
    manuscript_id: uuid.UUID
    job_type: AIJobType
    status: AIJobStatus
    provider: str | None
    model: str | None
    tokens_in: int | None
    tokens_out: int | None
    created_at: datetime
    before_ledger: Literal[True] = True


class MyAIRunPage(BaseModel):
    items: list[AIRunRead]
    next_cursor: uuid.UUID | None
    # Not paged; only on the first page
    before_ledger: list[PreLedgerJob]
