"""
What this install sends ARN about a job: the listing (SPEC-pool-connector R2,
R7). An allowlist, like the reviewer schemas in `peer-review`: job id, field,
keywords, the journal's country, fee and deadline, and nothing else. No
title, abstract, contributor, file or journal name.

It is registered in the anonymity suite (app/peer_review/registry.py) and
must match ARN's contract (pool-api.yaml `Listing`), which the tests check.
"""

import uuid
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

FLOOR_CENTS = 2000

Keyword = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)
]


def unique_keywords(keywords: list[str]) -> list[str]:
    if len({k.lower() for k in keywords}) != len(keywords):
        raise ValueError("Keywords must be unique.")
    return keywords


class Listing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: uuid.UUID
    field: str = Field(pattern=r"^[a-z_]+$", max_length=40)
    keywords: list[Keyword] = Field(min_length=1, max_length=5)
    # The journal's country, shown by choice (decided 2026-11-19)
    country: str = Field(pattern=r"^[A-Z]{2}$")
    fee_cents: int = Field(ge=FLOOR_CENTS)
    deadline_days: int = Field(ge=1, le=365)

    _unique = field_validator("keywords")(lambda cls, v: unique_keywords(v))
