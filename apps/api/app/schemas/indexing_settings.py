"""A journal's indexing settings (tasks/indexing X9). Secrets are write-only:
they go in, and only `…_set` comes out."""

import re

from pydantic import BaseModel, EmailStr, Field, field_validator

_PREFIX = re.compile(r"^10\.\d{4,9}$")
_TOKENS = re.compile(r"\{([^}]*)\}")
_LITERAL = re.compile(r"^[A-Za-z0-9._-]*$")


class IndexingSettingsView(BaseModel):
    doi_prefix: str | None
    doi_suffix_pattern: str
    crossref_depositor_name: str | None
    crossref_depositor_email: str | None
    crossref_username: str | None
    crossref_password_set: bool
    doaj_api_key_set: bool
    crossref_auto_deposit: bool
    doaj_auto_deposit: bool


class IndexingSettingsIn(BaseModel):
    """Only the fields sent change. A secret left out is kept; `null` clears it."""

    doi_prefix: str | None = None
    doi_suffix_pattern: str | None = Field(None, min_length=3, max_length=100)
    crossref_depositor_name: str | None = Field(None, max_length=255)
    crossref_depositor_email: EmailStr | None = None
    crossref_username: str | None = Field(None, max_length=255)
    crossref_password: str | None = Field(None, min_length=1, max_length=255)
    doaj_api_key: str | None = Field(None, min_length=1, max_length=255)
    crossref_auto_deposit: bool | None = None
    doaj_auto_deposit: bool | None = None

    @field_validator("doi_prefix")
    @classmethod
    def _prefix(cls, v: str | None) -> str | None:
        if v is not None and not _PREFIX.match(v):
            raise ValueError("A DOI prefix looks like 10.1234")
        return v

    @field_validator("doi_suffix_pattern")
    @classmethod
    def _pattern(cls, v: str | None) -> str | None:
        """{short_name} and {n} only, {n} required, no spaces (decision 6)."""
        if v is None:
            return v
        tokens = _TOKENS.findall(v)
        if "n" not in tokens or set(tokens) - {"short_name", "n"}:
            raise ValueError(
                "Use {n} and, if you like, {short_name}; nothing else in braces"
            )
        if not _LITERAL.match(_TOKENS.sub("", v)):
            raise ValueError("Use letters, digits, dots, hyphens and underscores only")
        return v
