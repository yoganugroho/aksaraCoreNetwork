"""Peer-review requests and the editor's views (SPEC-peer-review R1). Reviewer schemas come with P3–P4."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RoundView(BaseModel):
    """A round as the handling editor sees it."""

    id: uuid.UUID
    number: int
    version_number: int
    blind_mode: str
    review_copy_file_id: uuid.UUID | None
    # PENDING, CLEAN, HITS, NOT_SCANNED, FAILED or NOT_REQUIRED (files R4)
    review_copy_status: str | None
    # Invitations can be sent (double-blind: an editor confirmed the copy)
    releasable: bool
    started_at: datetime
    closed_at: datetime | None
    close_reason: str | None
    reopened_at: datetime | None
    invited: int
    accepted: int
    submitted: int


class CloseRoundIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=2000)


class InviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    name: str = Field(min_length=1, max_length=300)
    message: str | None = Field(default=None, max_length=2000)
    # Set after the editor saw the warnings (excluded, declined before)
    confirm: bool = False


class AssignmentView(BaseModel):
    """An invitation as the editor sees it, with the reviewer's name."""

    id: uuid.UUID
    invited_email: str
    invited_name: str
    status: str
    alias: str | None  # "Reviewer 2", once accepted
    invited_at: datetime
    responded_at: datetime | None
    due_at: datetime | None
    editor_message: str | None
    decline_reason: str | None
    suggested_alternate: str | None
    reminders_sent: int
    # A reviewer hired from the pool (pool-connector), and the reason given
    # when their one revision was asked for
    pool_job_id: uuid.UUID | None = None
    # A free pool job (diamond OA): approving pays nothing
    pool_job_free: bool = False
    revision_reason: str | None = None


class ExtendIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    due_at: datetime


class ReviewFileView(BaseModel):
    id: uuid.UUID
    original_filename: str
    filename: str


class ReviewView(BaseModel):
    """A review as the handling editor and EIC see it, with the reviewer's name (R5)."""

    assignment_id: uuid.UUID
    round_number: int
    alias: str | None
    reviewer_name: str
    reviewer_email: str
    status: str
    recommendation: str | None
    comments_to_author: str | None
    confidential_comments: str | None  # never in an author view
    answers: dict[str, int]
    assistant_used: bool
    submitted_at: datetime | None
    attachments: list[ReviewFileView]
    # Replaced after "Ask for one revision": kept in history, not in the
    # decision (SPEC-pool-connector R5)
    replaced: bool = False
