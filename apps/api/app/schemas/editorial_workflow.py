"""editorial-workflow request and response bodies."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.schemas.event import AuthorTimelineItem, EventResponse
from app.schemas.submission_check import SubmissionCheckView
from app.schemas.submissions import StaffSubmissionView, SubmissionRow


class AssignEditorIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID


class EditorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: uuid.UUID
    full_name: str
    email: str
    is_lead: bool
    assigned_at: datetime


class TemplateOut(BaseModel):
    id: str
    kind: str
    label: str


class ReasonOut(BaseModel):
    id: str
    label: str


class DeskMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version_id: uuid.UUID
    kind: str
    template_id: str
    reasons: list[str]
    body: str
    sent_by_id: uuid.UUID | None
    sent_at: datetime


class DeskContext(BaseModel):
    """The desk-review page (R3). `decisions` stays empty until the
    decisions module (M1-11). `submission_check` is the latest AI check of
    the latest version (W5), or null when none ran."""

    submission: StaffSubmissionView
    editors: list[EditorOut]
    actions: list[str]
    templates: list[TemplateOut]
    reasons: list[ReasonOut]
    messages: list[DeskMessageOut]
    decisions: list[dict[str, Any]] = []
    submission_check: SubmissionCheckView | None = None


class RenderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_id: str
    reasons: list[str] = []


class RenderOut(BaseModel):
    text: str


class DeskRejectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_id: str
    body: str


class ReturnIn(DeskRejectIn):
    reasons: list[str]


class StateOut(BaseModel):
    editorial_state: str


class TimelineOut(BaseModel):
    """`view` says which shape the items have: STAFF (whole events) or AUTHOR."""

    view: str
    items: list[EventResponse] | list[AuthorTimelineItem]


class QueueRow(SubmissionRow):
    lead_editor_id: uuid.UUID | None
    lead_editor_name: str | None


class QueueOut(BaseModel):
    needs_editor: list[QueueRow]
    desk_review: list[QueueRow]
    under_review: list[QueueRow]
    awaiting_decision: list[QueueRow]
    with_author: list[QueueRow]
