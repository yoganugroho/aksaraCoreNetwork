"""
Submission views (SPEC-submissions R8–R9, task S7). Each viewer has its own
schema built from an allowlist (ground rule 4):

- Author (submitter and linked co-authors): what was submitted, without the
  cover letter (staff only, R3), suggested reviewers (criterion 7) or
  contributor emails.
- Staff: adds the cover letter, contributor emails, suggested and excluded
  reviewers, the withdrawal reason and the contributor changes since the
  last version (decision 2).
"""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.file import AuthorFileView, StaffFileView
from app.schemas.submission_drafts import SuggestionOut, TextOut

# ── Lists ───────────────────────────────────────────────────────────────────


class SubmissionRow(BaseModel):
    id: uuid.UUID
    journal_id: uuid.UUID
    journal_name: str
    number: int | None
    display_number: str | None
    editorial_state: str
    version_number: int
    title: str | None
    submitted_at: datetime | None  # first submission
    updated_at: datetime  # last change


class SubmissionPage(BaseModel):
    items: list[SubmissionRow]
    total: int
    page: int
    page_size: int


# ── Details ─────────────────────────────────────────────────────────────────


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    number: int
    submitted_at: datetime | None


class AffiliationView(BaseModel):
    name: str
    ror_id: str | None


class AuthorContributorView(BaseModel):
    position: int
    given_name: str | None
    family_name: str | None
    display_name: str
    orcid_id: str | None
    orcid_verified: bool
    credit_roles: list[str]
    is_corresponding: bool
    affiliations: list[AffiliationView]


class StaffContributorView(AuthorContributorView):
    email: str | None
    linked: bool


class LicenseView(BaseModel):
    id: str | None
    url: str | None
    agreed_by: uuid.UUID | None
    agreed_at: datetime | None


class AuthorVersionView(BaseModel):
    """A submitted version, as frozen in its snapshot."""

    number: int
    submitted_at: datetime
    texts: list[TextOut]
    contributors: list[AuthorContributorView]
    references: list[str]
    declarations: dict[str, Any]
    response_to_reviewers: str | None
    license: LicenseView


class StaffVersionView(AuthorVersionView):
    contributors: list[StaffContributorView]
    cover_letter: str | None


class ContributorChanges(BaseModel):
    added: list[str]
    removed: list[str]
    order_changed: bool


class _Detail(BaseModel):
    id: uuid.UUID
    journal_id: uuid.UUID
    journal_name: str
    number: int | None
    display_number: str | None
    editorial_state: str
    version_number: int  # the current version, perhaps a revision draft
    versions: list[VersionOut]
    withdrawn_at: datetime | None
    updated_at: datetime


class AuthorSubmissionView(_Detail):
    submitted: AuthorVersionView | None  # None until first submitted
    files: list[AuthorFileView]


class StaffSubmissionView(_Detail):
    submitted: StaffVersionView
    withdrawal_reason: str | None
    reviewer_suggestions: list[SuggestionOut]
    contributor_changes: ContributorChanges | None  # None for version 1
    files: list[StaffFileView]


# ── Requests ────────────────────────────────────────────────────────────────


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WithdrawIn(_Strict):
    reason: str = Field(min_length=1, max_length=2000)


class ResponseToReviewersIn(_Strict):
    response_to_reviewers: str | None
