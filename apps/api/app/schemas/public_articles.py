"""Public shapes of issues and articles (SPEC-publishing R6). Allowlists: no
email, user id or reviewer field exists here to leak."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel


class PublicIssue(BaseModel):
    id: uuid.UUID
    volume: int | None
    number: str | None
    year: int
    title: str | None
    cover_date: date | None
    published_at: datetime | None


class PublicIssueRow(PublicIssue):
    article_count: int


class TocArticle(BaseModel):
    id: uuid.UUID
    status: str  # PUBLISHED or WITHDRAWN
    title: str | None
    authors: list[str]
    article_type: str | None
    doi: str | None
    first_page: str | None
    last_page: str | None
    article_number: str | None


class PublicToc(PublicIssue):
    articles: list[TocArticle]


class PublicJournalRef(BaseModel):
    short_name: str
    name: str
    issn_print: str | None
    issn_online: str | None
    publisher: str | None


class PublicText(BaseModel):
    language: str
    title: str | None
    abstract: str | None
    keywords: list[str]
    # Approved machine translations only; shown with a label (R7)
    machine_translated: bool


class PublicAffiliation(BaseModel):
    name: str
    ror: str | None  # https://ror.org/…


class PublicContributor(BaseModel):
    display_name: str
    given_name: str | None
    family_name: str | None
    orcid: str | None  # https://orcid.org/…
    orcid_verified: bool
    is_corresponding: bool
    credit_roles: list[str]
    affiliations: list[PublicAffiliation]


class PublicReference(BaseModel):
    raw: str
    doi: str | None
    structured: dict | None


class PublicArticle(BaseModel):
    id: uuid.UUID
    status: str
    journal: PublicJournalRef
    issue: PublicIssue
    texts: list[PublicText]
    contributors: list[PublicContributor]
    references: list[PublicReference]
    article_type: str | None
    license_url: str | None
    doi: str | None
    doi_url: str | None
    first_page: str | None
    last_page: str | None
    article_number: str | None
    published_at: datetime | None
    updated_at: datetime
    url: str
    pdf_url: str
