"""The AI submission check, staff only (SPEC-editorial-workflow AI section, task W5)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Flag(BaseModel):
    group: Literal["completeness", "scope", "format"]
    message: str
    evidence: str | None


class SubmissionCheckView(BaseModel):
    run_id: uuid.UUID
    version_number: int
    status: str  # SUCCEEDED, FAILED or REFUSED
    reason: str | None  # why it was refused or failed
    created_at: datetime
    flags: list[Flag]
    disposition: str  # PENDING until reviewed
    choices: list[Literal["keep", "discard"]] | None  # one per flag, once reviewed


class SubmissionCheckQueued(BaseModel):
    status: Literal["queued"] = "queued"


class SubmissionCheckReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    choices: list[Literal["keep", "discard"]] = Field(max_length=30)


class SubmissionCheckReviewOut(BaseModel):
    disposition: str
