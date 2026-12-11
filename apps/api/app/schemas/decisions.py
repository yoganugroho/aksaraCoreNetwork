"""The decision page, recommendations and drafts (SPEC-decisions R1–R3). Staff only."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator

from app.decisions.catalog import TYPES
from app.schemas.peer_review import ReviewFileView, ReviewView

NOTE_MAX = 50000
LETTER_MAX = 100000


def _known_type(v: str | None) -> str | None:
    if v is not None and v not in TYPES:
        raise ValueError(f"must be one of {', '.join(TYPES)}")
    return v


class ContextReviewView(ReviewView):
    review_id: uuid.UUID
    version_number: int


class RoundCounts(BaseModel):
    round_number: int
    counts: dict[str, int]


class DecisionView(BaseModel):
    """A sent decision with its letter, as staff see it."""

    id: uuid.UUID
    type: str
    version_number: int
    letter_text: str | None
    included_review_ids: list[uuid.UUID]
    revision_due_on: date | None
    sent_by: str | None
    sent_at: datetime


class RecommendationView(BaseModel):
    id: uuid.UUID
    type: str
    note: str
    recommended_by: str | None
    recommended_at: datetime


class VersionView(BaseModel):
    number: int
    submitted_at: datetime | None
    response_to_reviewers: str | None
    response_files: list[ReviewFileView]


class DraftView(BaseModel):
    id: uuid.UUID
    type: str
    status: str
    included_review_ids: list[uuid.UUID]
    revision_due_on: date | None
    letter_text: str | None
    attachments: list[ReviewFileView]


class IncludedReview(BaseModel):
    review_id: uuid.UUID
    alias: str


class PreviewView(BaseModel):
    """The draft as the author will get it."""

    subject: str
    letter_text: str
    revision_due_on: date | None
    reviews: list[IncludedReview]
    attachments: list[ReviewFileView]


class DecisionContext(BaseModel):
    draft: DraftView | None
    # Whether "Draft with AI" is shown (task D6)
    ai_draft_offered: bool
    reviews: list[ContextReviewView]
    recommendation_counts: list[RoundCounts]
    decisions: list[DecisionView]
    recommendations: list[RecommendationView]
    versions: list[VersionView]


class RecommendationIn(BaseModel):
    type: str
    note: str = Field(min_length=1, max_length=NOTE_MAX)

    _type = field_validator("type")(_known_type)


class DraftIn(BaseModel):
    """A new draft. Left out: all submitted reviews of the latest round, the
    type's due date, the rendered template."""

    type: str
    included_review_ids: list[uuid.UUID] = []
    revision_due_on: date | None = None
    letter_text: str | None = Field(default=None, max_length=LETTER_MAX)

    _type = field_validator("type")(_known_type)


class DraftUpdate(BaseModel):
    """Only the fields sent change. `letter_text: null` renders the template again."""

    type: str | None = None
    included_review_ids: list[uuid.UUID] | None = None
    revision_due_on: date | None = None
    letter_text: str | None = Field(default=None, max_length=LETTER_MAX)

    _type = field_validator("type")(_known_type)


# ── The author's view (R6) ──────────────────────────────────────────────────


class AuthorReview(BaseModel):
    """An included review as the author gets it: alias and comments only."""

    alias: str
    comments_to_author: str | None


class AuthorDecisionView(BaseModel):
    id: uuid.UUID
    type: str
    version_number: int
    letter_text: str | None
    revision_due_on: date | None
    sent_at: datetime | None
    reviews: list[AuthorReview]
    attachments: list[ReviewFileView]
