"""
The lists a submission is checked against (SPEC-submissions R2, R4, R6, R7),
kept as data. Adding a declaration or a submit check is an "ask first" change
in the spec; the code that reads these lists doesn't change.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.models.file import FileComponent
from app.models.journal import BlindMode

# ── Contributors (R4) ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class CreditRole:
    id: str
    name: str


# CRediT, the Contributor Roles Taxonomy (credit.niso.org): all 14 roles.
CREDIT_ROLES: tuple[CreditRole, ...] = (
    CreditRole("conceptualization", "Conceptualization"),
    CreditRole("data-curation", "Data curation"),
    CreditRole("formal-analysis", "Formal analysis"),
    CreditRole("funding-acquisition", "Funding acquisition"),
    CreditRole("investigation", "Investigation"),
    CreditRole("methodology", "Methodology"),
    CreditRole("project-administration", "Project administration"),
    CreditRole("resources", "Resources"),
    CreditRole("software", "Software"),
    CreditRole("supervision", "Supervision"),
    CreditRole("validation", "Validation"),
    CreditRole("visualization", "Visualization"),
    CreditRole("writing-original-draft", "Writing – original draft"),
    CreditRole("writing-review-editing", "Writing – review & editing"),
)

# ── Details (R3) ────────────────────────────────────────────────────────────

TITLE_MAX = 500
ABSTRACT_MAX = 5000
KEYWORDS_MAX = 10
KEYWORD_MAX = 100
REFERENCES_MAX = 500
REFERENCE_MAX = 2000
COVER_LETTER_MAX = 10000
RESPONSE_TO_REVIEWERS_MAX = 50000
DECLARATION_TEXT_MAX = 5000

# ── Journal facts the checks need ───────────────────────────────────────────


@dataclass(frozen=True)
class JournalFacts:
    """What a submission is checked against, read from journal settings."""

    open_for_submissions: bool
    primary_language: str
    other_languages: tuple[str, ...]
    blind_mode: BlindMode
    author_disclosure_required: bool
    author_consent_required: bool

    @property
    def languages(self) -> tuple[str, ...]:
        return (self.primary_language, *self.other_languages)


# ── Declarations (R6) ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class Declaration:
    id: str
    name: str
    required_when: Callable[[JournalFacts], bool]


DECLARATIONS: tuple[Declaration, ...] = (
    Declaration("ai_use", "Use of AI", lambda j: j.author_disclosure_required),
    Declaration("conflicts", "Conflicts of interest", lambda j: True),
    Declaration("funding", "Funding", lambda j: False),
    Declaration("ethics", "Ethics", lambda j: False),
)

# ── Files (R2) ──────────────────────────────────────────────────────────────

REQUIRED_COMPONENTS: dict[BlindMode, tuple[FileComponent, ...]] = {
    BlindMode.SINGLE_BLIND: (FileComponent.MANUSCRIPT,),
    BlindMode.DOUBLE_BLIND: (
        FileComponent.MANUSCRIPT,
        FileComponent.BLINDED_MANUSCRIPT,
        FileComponent.TITLE_PAGE,
    ),
}

# The component whose PDF becomes the review copy (files R4: review copies are
# always PDF, so a DOCX manuscript needs a PDF next to it).
REVIEW_SOURCE: dict[BlindMode, FileComponent] = {
    BlindMode.SINGLE_BLIND: FileComponent.MANUSCRIPT,
    BlindMode.DOUBLE_BLIND: FileComponent.BLINDED_MANUSCRIPT,
}

# ── Submit checks (R7), in the order they're reported ───────────────────────


@dataclass(frozen=True)
class SubmitCheck:
    id: str
    name: str


SUBMIT_CHECKS: tuple[SubmitCheck, ...] = (
    SubmitCheck("journal-open", "The journal is open for submissions"),
    SubmitCheck("files", "The files the journal asks for"),
    SubmitCheck("texts", "Title and abstract in the journal's primary language"),
    SubmitCheck("contributors", "At least one author, with valid ORCID and ROR ids"),
    SubmitCheck(
        "corresponding-author", "Exactly one corresponding author, with an email"
    ),
    SubmitCheck("declarations", "The declarations the journal requires"),
    SubmitCheck("license", "Agreement to the license"),
    SubmitCheck("consent", "Consent to AI processing, when the journal requires it"),
    SubmitCheck("response-to-reviewers", "A response to reviewers, for a revision"),
    # Submissions M2 delta 1: a machine-translated text is the author's to approve
    SubmitCheck(
        "translation-approved", "Every machine-translated text approved by the author"
    ),
)
