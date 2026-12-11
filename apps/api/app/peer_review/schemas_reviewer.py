"""
What an invitee and a reviewer may see and send (SPEC-peer-review R2, R4;
domain-model leak path 1). Every reviewer-facing response is one of these
allowlists, never a staff view with fields removed (ground rule 4).
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.auth import RegisterRequest


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InvitationTokenIn(_Strict):
    token: str = Field(min_length=1, max_length=256)


class InviteeView(BaseModel):
    """Before accepting: the invitation and the paper's title and abstract only."""

    invited_name: str
    invited_email: str
    journal_name: str
    title: str
    abstract: str
    review_days: int
    editor_message: str | None


class AcceptedView(BaseModel):
    alias: str  # "Reviewer 2"
    due_at: str


class RegisterAndAcceptIn(InvitationTokenIn):
    """Create the account with the invited address and accept, in one step."""

    full_name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    affiliation: str | None = Field(default=None, max_length=500)

    def registration(self, email: str) -> RegisterRequest:
        # Same password rules as normal registration
        return RegisterRequest(
            email=email,
            password=self.password,
            full_name=self.full_name,
            affiliation=self.affiliation,
        )


class DeclineInvitationIn(InvitationTokenIn):
    reason: str | None = Field(default=None, max_length=2000)
    suggested_alternate: str | None = Field(default=None, max_length=500)


# ── The portal (R4, R5) ─────────────────────────────────────────────────────


class ReviewerFile(BaseModel):
    """A file a reviewer may download: no original name, uploader or key (files R5)."""

    id: str
    filename: str
    size_bytes: int | None
    media_type: str | None


class ReviewDraft(BaseModel):
    recommendation: str | None
    comments_to_author: str | None
    confidential_comments: str | None
    answers: dict[str, int]
    submitted_at: str | None


class FormQuestion(BaseModel):
    id: str
    text: str
    scale: int


class FormRecommendation(BaseModel):
    id: str
    name: str


class AssignmentRow(BaseModel):
    id: str
    alias: str
    journal_name: str
    title: str
    status: str
    due_at: str | None
    round_open: bool


class PortalView(AssignmentRow):
    """The reviewer schema (leak path 1): the paper as submitted, without
    authors, declarations, cover letter or suggestions."""

    abstract: str
    keywords: list[str]
    review_guidelines: str | None
    review_copy: ReviewerFile | None  # only once releasable
    attachments: list[ReviewerFile]
    review: ReviewDraft | None
    # The editor asked for one revision of the submitted review: why
    # (pool reviewers only, SPEC-pool-connector R5)
    revision_reason: str | None = None
    questions: list[FormQuestion]
    recommendations: list[FormRecommendation]
    assistant_offered: bool  # the journal allows the review assistant


# ── The review assistant (SPEC-peer-review AI) ──────────────────────────────


class AssistantComment(BaseModel):
    """A draft comment from the assistant: the reviewer's to keep, edit or discard."""

    id: str
    agent: str | None
    kind: str  # major, minor, suggestion, strength
    section: str | None
    content: str
    evidence_quote: str | None
    status: str  # pending, kept, edited, discarded
    edited_text: str | None


class AssistantView(BaseModel):
    offered: bool
    status: (
        str | None
    )  # the latest run: PENDING, RUNNING, SUCCESS, FAILED; None if never run
    comments: list[AssistantComment]


class AssistantChoiceIn(_Strict):
    action: Literal["keep", "edit", "discard"]
    text: str | None = Field(default=None, max_length=50000)


class ReviewIn(_Strict):
    """Autosave: only the fields sent change."""

    recommendation: str | None = None
    comments_to_author: str | None = None
    confidential_comments: str | None = None
    answers: dict[str, int] | None = None
