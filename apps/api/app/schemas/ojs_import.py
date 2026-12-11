"""Response shapes of the OJS import API (SPEC-ojs-import R1)."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ImportRunView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    journal_id: uuid.UUID
    status: str
    ojs_version: str | None
    report: dict[str, Any]
    fills: dict[str, Any]
    created_by: uuid.UUID | None
    confirmed_by: uuid.UUID | None
    confirmed_at: datetime | None
    created_at: datetime


class ImportRunRow(BaseModel):
    """A run in the list: no report, a summary of it."""

    id: uuid.UUID
    status: str
    ojs_version: str | None
    summary: dict[str, Any]
    created_by: uuid.UUID | None
    confirmed_at: datetime | None
    created_at: datetime


# ── Fills (R8): what the manager adds where the export has nothing ────────

_URL = r"^https?://\S+$"


class LicenseDefault(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_year: int = Field(ge=1000, le=2999)
    to_year: int = Field(ge=1000, le=2999)
    license_url: str = Field(max_length=500, pattern=_URL)

    @model_validator(mode="after")
    def _range(self) -> "LicenseDefault":
        if self.from_year > self.to_year:
            raise ValueError("from_year comes before to_year")
        return self


class AffiliationSplit(BaseModel):
    """One author's affiliation string, as the export has it, split in two
    or more."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    author: int = Field(ge=1)  # position, from 1
    from_: str = Field(alias="from", min_length=1, max_length=500)
    into: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(
        min_length=2
    )


class ArticleFill(BaseModel):
    # No ORCID iD, ever (R8): an unknown key is refused
    model_config = ConfigDict(extra="forbid")

    license_url: str | None = Field(None, max_length=500, pattern=_URL)
    article_type: str | None = Field(None, min_length=1, max_length=100)
    affiliations: list[AffiliationSplit] = []


class FillsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    license_defaults: list[LicenseDefault] = []
    articles: dict[str, ArticleFill] = {}
