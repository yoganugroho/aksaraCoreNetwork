"""Request and response shapes of the production API (SPEC-production R1-R5)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.schemas.submissions import SubmissionRow


class SkipIn(BaseModel):
    note: str


class StateView(BaseModel):
    editorial_state: str


class RoundView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    number: int
    status: str
    editor_file_id: uuid.UUID
    editor_note: str
    sent_at: datetime
    answered_at: datetime | None
    answer_note: str | None
    author_file_id: uuid.UUID | None


class GalleyView(BaseModel):
    file_id: uuid.UUID
    original_filename: str
    size_bytes: int | None
    uploaded_at: datetime
    # "no-text-layer": indexers can't read it (R3)
    warnings: list[str]


class ProofView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    galley_file_id: uuid.UUID
    status: str
    requested_at: datetime
    author_answered_at: datetime | None
    author_note: str | None
    author_file_id: uuid.UUID | None
    signed_off_at: datetime | None
    override_reason: str | None


class SkipView(BaseModel):
    skipped_at: datetime
    note: str | None  # staff only


class GalleyRow(BaseModel):
    file_id: uuid.UUID
    original_filename: str
    uploaded_at: datetime
    current: bool
    signed_off: bool


class ProductionView(BaseModel):
    editorial_state: str
    # editor, author, or publishing (the galley is signed off); None outside production
    turn: str | None
    since: datetime | None
    skip: SkipView | None
    rounds: list[RoundView]
    galleys: list[GalleyRow]
    proofs: list[ProofView]  # override_reason is staff only
    # What the caller may do now, by the route's last path segment
    actions: list[str]


class ProductionQueueRow(SubmissionRow):
    turn: str | None
    since: datetime | None


class ProductionQueue(BaseModel):
    items: list[ProductionQueueRow]
