"""
Draft requests and the submitter's draft view (SPEC-submissions R1–R6).
Requests forbid unknown fields; the service checks values against the catalog.
"""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.schemas.file import AuthorFileView


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TextIn(_Strict):
    title: str | None = None
    abstract: str | None = None
    keywords: list[str] | None = None


class TextOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    language: str
    title: str | None
    abstract: str | None
    keywords: list[str] | None
    # Machine-translated until the author approves it (submissions M2 delta 1)
    machine_translated: bool = False
    approved_at: datetime | None = None


class AffiliationIn(_Strict):
    name: str = Field(max_length=500)
    ror_id: str | None = Field(default=None, max_length=40)


class ContributorIn(_Strict):
    given_name: str | None = Field(default=None, max_length=200)
    family_name: str | None = Field(default=None, max_length=200)
    display_name: str = Field(max_length=300)
    email: EmailStr | None = None
    # Not `orcid_id`: no request may carry that name (SPEC-identity R4); a typed
    # iD is stored on the contributor, unverified.
    orcid_ref: str | None = Field(default=None, max_length=60)
    credit_roles: list[str] = Field(default_factory=list, max_length=14)
    is_corresponding: bool = False
    affiliations: list[AffiliationIn] = Field(default_factory=list, max_length=10)


class AffiliationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    ror_id: str | None


class ContributorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    position: int
    given_name: str | None
    family_name: str | None
    display_name: str
    email: str | None
    orcid_id: str | None
    orcid_verified: bool
    credit_roles: list[str]
    is_corresponding: bool
    # Co-author confirmation (R5): PENDING, CONFIRMED, DECLINED, or none asked
    confirmation: str | None = None
    linked: bool = False
    affiliations: list[AffiliationOut]

    @classmethod
    def of(cls, c) -> "ContributorOut":
        out = cls.model_validate(c)
        out.linked = c.user_id is not None
        return out


class ContributorsIn(_Strict):
    contributors: list[ContributorIn] = Field(max_length=100)


class ReferencesIn(_Strict):
    references: list[str]


class CoverLetterIn(_Strict):
    cover_letter: str | None


class DeclarationsIn(_Strict):
    declarations: dict[str, Any]


class SuggestionIn(_Strict):
    kind: Literal["SUGGESTED", "EXCLUDED"]
    name: str = Field(max_length=300)
    email: EmailStr | None = None
    reason: str | None = Field(default=None, max_length=2000)


class SuggestionsIn(_Strict):
    reviewer_suggestions: list[SuggestionIn] = Field(max_length=40)


class SuggestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    name: str
    email: str | None
    reason: str | None


class ConsentOut(BaseModel):
    ai_consent_at: datetime


class DraftLicense(BaseModel):
    id: str
    name: str
    url: str


class DraftJournal(BaseModel):
    """What the wizard needs from the journal's settings (not staff-only ones)."""

    id: uuid.UUID
    name: str
    short_name: str
    primary_language: str | None
    other_languages: list[str]
    blind_mode: str
    license: DraftLicense | None
    allow_suggested_reviewers: bool
    require_coauthor_confirmation: bool
    author_disclosure_required: bool
    author_consent_required: bool
    # "Fill in from my file" is offered (the server still checks every run)
    extraction_allowed: bool
    # "Translate with AI" is offered (PB8; the server still checks every run)
    translation_allowed: bool
    ai_policy: list[str]


class StartDraftIn(_Strict):
    short_name: str = Field(max_length=20)


class DraftView(BaseModel):
    """Everything the submitter entered, to resume the wizard."""

    id: uuid.UUID
    journal_id: uuid.UUID
    journal: DraftJournal
    editorial_state: str
    version_number: int
    texts: list[TextOut]
    reference_list: list[str]
    cover_letter: str | None
    response_to_reviewers: str | None  # revision drafts (R8)
    contributors: list[ContributorOut]
    declarations: dict[str, Any]
    ai_consent_at: datetime | None
    reviewer_suggestions: list[SuggestionOut]
    files: list[AuthorFileView]
    waiting_for_coauthors: bool = False
    created_at: datetime
    updated_at: datetime


class SubmitIn(_Strict):
    license_agreed: bool


class SubmitOut(BaseModel):
    id: uuid.UUID
    # Empty while the co-authors confirm (R5)
    number: int | None
    display_number: str | None
    editorial_state: str
    version_number: int
    submitted_at: datetime | None
    waiting_for_coauthors: bool


class TokenIn(_Strict):
    token: str = Field(max_length=200)


class DeclineIn(TokenIn):
    reason: str | None = Field(default=None, max_length=2000)


class CoauthorRequestView(BaseModel):
    contributor_name: str
    title: str
    journal_name: str
    submitter_name: str


class ConfirmOut(BaseModel):
    submitted: bool


# ── Metadata suggestions (AI) ──────────────────────────────────────────────


class ExtractionOut(BaseModel):
    job_id: uuid.UUID
    status: str


class SuggestedContributor(BaseModel):
    given_name: str | None
    family_name: str | None
    display_name: str
    email: str | None
    orcid_id: str | None  # never verified
    affiliations: list[str]
    is_corresponding: bool


class SuggestionsView(BaseModel):
    run_id: uuid.UUID
    disposition: str
    title: str | None
    abstract: str | None
    keywords: list[str]
    contributors: list[SuggestedContributor]
    references: list[str]


class Choice(_Strict):
    action: Literal["accept", "edit", "discard"]
    value: Any = None  # the author's version, for "edit"


class ReviewSuggestionsIn(_Strict):
    title: Choice | None = None
    abstract: Choice | None = None
    keywords: Choice | None = None
    contributors: list[Choice | None] = Field(default_factory=list)
    references: list[Choice | None] = Field(default_factory=list)


class ReviewSuggestionsOut(BaseModel):
    disposition: str
