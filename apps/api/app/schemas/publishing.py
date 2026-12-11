"""Request and response shapes of the publishing staff API (SPEC-publishing R1-R3)."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.identity.orcid import valid_orcid_id


class IssueIn(BaseModel):
    volume: int | None = Field(None, ge=1)
    number: str | None = Field(None, min_length=1, max_length=20)
    year: int = Field(ge=1000, le=2999)
    title: str | None = Field(None, max_length=500)
    cover_date: date | None = None


class IssueView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    journal_id: uuid.UUID
    volume: int | None
    number: str | None
    year: int
    title: str | None
    cover_date: date | None
    status: str
    published_at: datetime | None


class IssueArticleRow(BaseModel):
    id: uuid.UUID
    title: str | None
    source: str
    status: str
    position: int
    manuscript_id: uuid.UUID | None
    has_galley: bool


class IssueDetail(IssueView):
    articles: list[IssueArticleRow]


class ScheduleIn(BaseModel):
    manuscript_id: uuid.UUID


class OrderIn(BaseModel):
    article_ids: list[uuid.UUID]


class TextIn(BaseModel):
    language: str = Field(min_length=2, max_length=35)
    title: str | None = Field(None, max_length=500)
    abstract: str | None = None
    keywords: list[str] = []


class AffiliationIn(BaseModel):
    name: str = Field(min_length=1, max_length=500)
    ror_id: str | None = Field(None, max_length=9)


class ContributorIn(BaseModel):
    given_name: str | None = Field(None, max_length=200)
    family_name: str | None = Field(None, max_length=200)
    display_name: str = Field(min_length=1, max_length=300)
    # Not `orcid_id`: no request may carry that name (SPEC-identity R4). A
    # typed iD is stored on the article unverified.
    orcid_ref: str | None = Field(None, max_length=19)
    credit_roles: list[str] = []
    is_corresponding: bool = False
    affiliations: list[AffiliationIn] = []

    @field_validator("orcid_ref")
    @classmethod
    def _orcid(cls, v: str | None) -> str | None:
        if v is not None and not valid_orcid_id(v):
            raise ValueError("not a valid ORCID iD (format or check digit)")
        return v


class ArticleIn(BaseModel):
    """A hand-entered article (R2 `MANUAL`); the PDF comes as a file part."""

    issue_id: uuid.UUID
    texts: list[TextIn] = Field(min_length=1)
    contributors: list[ContributorIn] = []
    references: list[str] = []
    license_url: str | None = Field(None, max_length=500)
    article_type: str | None = Field(None, max_length=100)
    doi: str | None = Field(None, max_length=255)
    first_page: str | None = Field(None, max_length=20)
    last_page: str | None = Field(None, max_length=20)
    article_number: str | None = Field(None, max_length=50)

    @model_validator(mode="after")
    def _pages_or_number(self) -> "ArticleIn":
        if self.article_number and (self.first_page or self.last_page):
            raise ValueError("give pages or an article number, not both")
        return self


class ArticleEdit(BaseModel):
    """Only the fields sent change (R3); lists replace what was there."""

    issue_id: uuid.UUID | None = None
    texts: list[TextIn] | None = Field(None, min_length=1)
    contributors: list[ContributorIn] | None = None
    references: list[str] | None = None
    license_url: str | None = Field(None, max_length=500)
    article_type: str | None = Field(None, max_length=100)
    first_page: str | None = Field(None, max_length=20)
    last_page: str | None = Field(None, max_length=20)
    article_number: str | None = Field(None, max_length=50)


class DoiIn(BaseModel):
    doi: str | None = Field(None, max_length=255)


class ArticleView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    journal_id: uuid.UUID
    issue_id: uuid.UUID
    manuscript_id: uuid.UUID | None
    source: str
    status: str
    position: int
    article_type: str | None
    license_url: str | None
    doi: str | None
    first_page: str | None
    last_page: str | None
    article_number: str | None
    published_at: datetime | None
    withdrawn_at: datetime | None
    withdrawn_reason: str | None


class StaffText(BaseModel):
    language: str
    title: str | None
    abstract: str | None
    keywords: list[str]
    machine_translated: bool
    approved_at: datetime | None


class StaffAffiliation(BaseModel):
    name: str
    ror_id: str | None


class StaffContributor(BaseModel):
    given_name: str | None
    family_name: str | None
    display_name: str
    orcid_id: str | None  # output only; requests send `orcid_ref`
    orcid_verified: bool
    credit_roles: list[str]
    is_corresponding: bool
    affiliations: list[StaffAffiliation]


class StaffGalley(BaseModel):
    file_id: uuid.UUID
    original_filename: str


class ArticleDetail(ArticleView):
    texts: list[StaffText]
    contributors: list[StaffContributor]
    references: list[str]
    galleys: list[StaffGalley]
    doi_registered: bool


class WithdrawIn(BaseModel):
    reason: str | None = Field(None, max_length=2000)


class ArticleCheck(BaseModel):
    article_id: uuid.UUID
    # Ids from publishing.catalog.PUBLISH_CHECK
    missing: list[str]


class PublishCheck(BaseModel):
    ready: bool
    articles: list[ArticleCheck]


class TranslateIn(BaseModel):
    language: str = Field(min_length=2, max_length=35)


class TranslatedText(BaseModel):
    """A text after translating or approving (PB8); also a draft's."""

    model_config = ConfigDict(from_attributes=True)

    language: str
    title: str | None
    abstract: str | None
    keywords: list[str] | None
    machine_translated: bool
    approved_at: datetime | None


class ReferenceStructure(BaseModel):
    """A reference split into fields (PB9); anything not given is null."""

    authors: list[str] = []
    title: str | None = Field(None, max_length=1000)
    container: str | None = Field(None, max_length=500)
    year: str | None = Field(None, max_length=20)
    volume: str | None = Field(None, max_length=50)
    issue: str | None = Field(None, max_length=50)
    pages: str | None = Field(None, max_length=50)


class ReferenceDraft(BaseModel):
    position: int = Field(ge=1)
    structured: ReferenceStructure
    doi: str | None = Field(None, max_length=255)


class ReferenceDrafts(BaseModel):
    run_id: uuid.UUID
    drafts: list[ReferenceDraft]


class DecideIn(BaseModel):
    """The drafts the editor accepts, edited or not; the rest are discarded."""

    accepted: list[ReferenceDraft]


class StructuredReference(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    position: int
    raw: str
    structured: dict | None
    doi: str | None
