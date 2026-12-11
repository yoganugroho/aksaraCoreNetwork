"""
Validators for a submission (SPEC-submissions R3, R4, R6, R7). Pure.

Field validators return the value to store or raise ValueError with a message
for the problem response. `check_submission` runs every submit check on a
draft and returns all failures at once, so one 422 can list them (R7).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.files.types import PDF
from app.identity.orcid import valid_orcid_id
from app.models.file import FileComponent
from app.submissions.catalog import (
    ABSTRACT_MAX,
    CREDIT_ROLES,
    DECLARATION_TEXT_MAX,
    DECLARATIONS,
    KEYWORD_MAX,
    KEYWORDS_MAX,
    REQUIRED_COMPONENTS,
    REVIEW_SOURCE,
    TITLE_MAX,
    JournalFacts,
)

_CREDIT_IDS = frozenset(r.id for r in CREDIT_ROLES)
_DECLARATION_IDS = frozenset(d.id for d in DECLARATIONS)

# ── Identifiers ─────────────────────────────────────────────────────────────

_ORCID_PREFIX = re.compile(r"^https?://(www\.)?orcid\.org/", re.I)
_ROR_PREFIX = re.compile(r"^https?://(www\.)?ror\.org/", re.I)
# Crockford base32 without I, L, O, U; a ROR id is "0", six of these, then
# a two-digit checksum.
_CROCKFORD = "0123456789abcdefghjkmnpqrstvwxyz"
_ROR = re.compile(r"0[0-9a-hjkmnp-tv-z]{6}[0-9]{2}")


def check_orcid(value: str) -> str:
    """`0000-0002-1825-0097`, or the same as an orcid.org link; stored bare."""
    orcid = _ORCID_PREFIX.sub("", value.strip()).upper()
    if not valid_orcid_id(orcid):
        raise ValueError("An ORCID iD looks like 0000-0002-1825-0097; check the digits")
    return orcid


def check_ror(value: str) -> str:
    """`05dxps055`, or the same as a ror.org link; stored bare and lowercase."""
    ror = _ROR_PREFIX.sub("", value.strip()).lower()
    if not _ROR.fullmatch(ror):
        raise ValueError("A ROR id looks like 05dxps055: nine letters and digits")
    number = 0
    for char in ror[:7]:
        number = number * 32 + _CROCKFORD.index(char)
    if ror[7:] != f"{98 - (number * 100) % 97:02d}":
        raise ValueError("This ROR id's check digits are wrong")
    return ror


# ── Details ─────────────────────────────────────────────────────────────────


def check_language(tag: str, journal: JournalFacts) -> str:
    if tag not in journal.languages:
        raise ValueError("This journal doesn't publish in that language")
    return tag


def check_title(value: str) -> str:
    title = value.strip()
    if not title:
        raise ValueError("Enter a title")
    if len(title) > TITLE_MAX:
        raise ValueError(f"Keep the title to {TITLE_MAX} characters")
    return title


def check_abstract(value: str) -> str:
    abstract = value.strip()
    if not abstract:
        raise ValueError("Enter an abstract")
    if len(abstract) > ABSTRACT_MAX:
        raise ValueError(f"Keep the abstract to {ABSTRACT_MAX} characters")
    return abstract


def check_keywords(values: list[str]) -> list[str]:
    keywords = [k.strip() for k in values]
    if len(keywords) > KEYWORDS_MAX:
        raise ValueError(f"Use at most {KEYWORDS_MAX} keywords")
    if any(not k for k in keywords):
        raise ValueError("A keyword can't be empty")
    if any(len(k) > KEYWORD_MAX for k in keywords):
        raise ValueError(f"Keep each keyword to {KEYWORD_MAX} characters")
    return keywords


def check_credit_roles(values: list[str]) -> list[str]:
    """Known CRediT role ids, each once, in the order given."""
    unknown = [v for v in values if v not in _CREDIT_IDS]
    if unknown:
        raise ValueError(f"Unknown CRediT role: {unknown[0]}")
    return list(dict.fromkeys(values))


# ── Declarations ────────────────────────────────────────────────────────────


def _text(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Describe {what}")
    if len(value) > DECLARATION_TEXT_MAX:
        raise ValueError(f"Keep it to {DECLARATION_TEXT_MAX} characters")
    return value.strip()


def check_declaration(declaration_id: str, value: Any) -> Any:
    """The shape of one declaration's answer; whether it's required is R7's job."""
    if declaration_id not in _DECLARATION_IDS:
        raise ValueError(f"Unknown declaration: {declaration_id}")
    if declaration_id == "ai_use":
        if not isinstance(value, dict) or not isinstance(value.get("used"), bool):
            raise ValueError("Say whether you used AI")
        if not value["used"]:
            return {"used": False}
        return {
            "used": True,
            "description": _text(value.get("description"), "how you used AI"),
        }
    if declaration_id == "conflicts":
        if not isinstance(value, dict) or not isinstance(value.get("none"), bool):
            raise ValueError(
                "Declare your conflicts of interest, or that there are none"
            )
        if value["none"]:
            return {"none": True}
        return {
            "none": False,
            "text": _text(value.get("text"), "the conflicts of interest"),
        }
    if declaration_id == "funding":
        if not isinstance(value, list) or len(value) > 20:
            raise ValueError("List up to 20 funders")
        out = []
        for entry in value:
            funder = entry.get("funder") if isinstance(entry, dict) else None
            if not isinstance(funder, str) or not funder.strip() or len(funder) > 300:
                raise ValueError("Each funding entry needs the funder's name")
            grant = entry.get("grant") or ""
            if not isinstance(grant, str) or len(grant) > 100:
                raise ValueError("Keep a grant number to 100 characters")
            out.append({"funder": funder.strip(), "grant": grant.strip()})
        return out
    return _text(value, "the ethics approval")  # ethics


# ── The whole draft (R7) ────────────────────────────────────────────────────


@dataclass(frozen=True)
class TextDraft:
    title: str | None = None
    abstract: str | None = None
    # Machine-translated and not approved yet (submissions M2 delta 1)
    unapproved_translation: bool = False


@dataclass(frozen=True)
class ContributorDraft:
    display_name: str
    email: str | None = None
    orcid_id: str | None = None
    ror_ids: tuple[str, ...] = ()
    is_corresponding: bool = False


@dataclass(frozen=True)
class FileDraft:
    component: FileComponent | None
    media_type: str


@dataclass(frozen=True)
class SubmissionDraft:
    version_number: int = 1
    texts: dict[str, TextDraft] = field(default_factory=dict)
    contributors: tuple[ContributorDraft, ...] = ()
    files: tuple[FileDraft, ...] = ()
    declarations: dict[str, Any] = field(default_factory=dict)
    license_agreed: bool = False
    consent_given: bool = False
    response_to_reviewers: str | None = None
    # A decision asked for this revision (REVISION_REQUESTED). A desk return
    # opens a new version too, but there are no reviewers to answer.
    revision_requested: bool = False


@dataclass(frozen=True)
class Failure:
    check: str  # an id from catalog.SUBMIT_CHECKS
    field: str | None
    message: str


def _valid(check, value) -> bool:
    try:
        check(value)
    except ValueError:
        return False
    return True


def check_submission(draft: SubmissionDraft, journal: JournalFacts) -> list[Failure]:
    """Every submit check that fails, in catalog order. Empty means submittable."""
    out: list[Failure] = []

    if not journal.open_for_submissions:
        out.append(
            Failure("journal-open", None, "The journal isn't taking submissions now")
        )

    components = {f.component for f in draft.files}
    for component in REQUIRED_COMPONENTS[journal.blind_mode]:
        if component not in components:
            out.append(Failure("files", f"files.{component.value}", "Upload this file"))
    source = REVIEW_SOURCE[journal.blind_mode]
    if source in components and not any(
        f.component == source and f.media_type == PDF for f in draft.files
    ):
        out.append(
            Failure("files", f"files.{source.value}", "Reviewers get a PDF: add one")
        )

    primary = draft.texts.get(journal.primary_language) or TextDraft()
    for part in ("title", "abstract"):
        if not (getattr(primary, part) or "").strip():
            out.append(
                Failure(
                    "texts",
                    f"texts.{journal.primary_language}.{part}",
                    f"Enter the {part}",
                )
            )

    if not draft.contributors:
        out.append(Failure("contributors", "contributors", "Add at least one author"))
    for i, c in enumerate(draft.contributors):
        if c.orcid_id and not _valid(check_orcid, c.orcid_id):
            out.append(
                Failure(
                    "contributors", f"contributors.{i}.orcid_id", "Check this ORCID iD"
                )
            )
        if any(not _valid(check_ror, r) for r in c.ror_ids):
            out.append(
                Failure(
                    "contributors",
                    f"contributors.{i}.affiliations",
                    "Check this ROR id",
                )
            )

    corresponding = [c for c in draft.contributors if c.is_corresponding]
    if len(corresponding) != 1:
        out.append(
            Failure(
                "corresponding-author",
                "contributors",
                "Mark exactly one corresponding author",
            )
        )
    elif not (corresponding[0].email or "").strip():
        out.append(
            Failure(
                "corresponding-author",
                "contributors",
                "The corresponding author needs an email",
            )
        )

    for d in DECLARATIONS:
        value = draft.declarations.get(d.id)
        if value is None:
            if d.required_when(journal):
                out.append(
                    Failure(
                        "declarations",
                        f"declarations.{d.id}",
                        "Answer this declaration",
                    )
                )
        elif not _valid(lambda v, i=d.id: check_declaration(i, v), value):
            out.append(
                Failure(
                    "declarations", f"declarations.{d.id}", "Check this declaration"
                )
            )

    if not draft.license_agreed:
        out.append(Failure("license", "license", "Agree to the license"))

    if journal.author_consent_required and not draft.consent_given:
        out.append(
            Failure(
                "consent", "consent", "This journal needs your consent to AI processing"
            )
        )

    if draft.revision_requested and not (
        (draft.response_to_reviewers or "").strip()
        or FileComponent.RESPONSE_TO_REVIEWERS in components
    ):
        out.append(
            Failure(
                "response-to-reviewers",
                "response_to_reviewers",
                "Respond to the reviewers",
            )
        )

    for language, text in sorted(draft.texts.items()):
        if text.unapproved_translation:
            out.append(
                Failure(
                    "translation-approved",
                    f"texts.{language}",
                    "Approve or correct the machine translation first",
                )
            )
    return out
