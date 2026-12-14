"""
What this install sends ARN about a job: the listing (SPEC-pool-connector R2,
R7). An allowlist, like the reviewer schemas in `peer-review`: job id, field,
keywords, the journal's country, the manuscript's language, free or the fee,
and the deadline, and nothing else. No title, abstract, contributor, file or
journal name.

It is registered in the anonymity suite (app/peer_review/registry.py) and
must match ARN's contract (pool-api.yaml `Listing`), which the tests check.
"""

import uuid
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

FLOOR_CENTS = 2000
# BCP 47, as ARN checks it (pool-api.yaml Language)
LANGUAGE_PATTERN = r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$"

Keyword = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)
]


def unique_keywords(keywords: list[str]) -> list[str]:
    if len({k.lower() for k in keywords}) != len(keywords):
        raise ValueError("Keywords must be unique.")
    return keywords


def fee_matches_free(free: bool, fee_cents: int | None) -> None:
    """A free job has no fee; a paid job needs one (pool-api.yaml Listing)."""
    if free and fee_cents is not None:
        raise ValueError("A free job has no fee.")
    if not free and fee_cents is None:
        raise ValueError("Enter the fee, or make the job free.")


class Listing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: uuid.UUID
    field: str = Field(pattern=r"^[a-z_]+$", max_length=40)
    keywords: list[Keyword] = Field(min_length=1, max_length=5)
    # The journal's country, shown by choice (decided 2026-11-19)
    country: str = Field(pattern=r"^[A-Z]{2}$")
    # The manuscript's language, shown by choice (decided 2026-12-07)
    language: str = Field(pattern=LANGUAGE_PATTERN, max_length=35)
    free: bool = False
    fee_cents: int | None = Field(default=None, ge=FLOOR_CENTS)
    deadline_days: int = Field(ge=1, le=365)

    _unique = field_validator("keywords")(lambda cls, v: unique_keywords(v))

    @model_validator(mode="after")
    def _fee(self):
        fee_matches_free(self.free, self.fee_cents)
        return self

    def to_arn(self) -> dict:
        """The request body: a free job sends no `fee_cents`, a paid one no
        `free`."""
        return self.model_dump(mode="json", exclude_defaults=True)
