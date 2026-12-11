"""
The lists journal settings choose from (SPEC-journal-setup R2, R4, R5), kept
as data. Adding a language is one line here; a new assistant id is an
"ask first" change in the spec, and `ai-gateway` imports ASSISTANTS from here.
Served to the web form by GET /journal-setup/catalog.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    tag: str  # BCP 47
    name: str


@dataclass(frozen=True)
class License:
    id: str  # SPDX identifier
    name: str
    url: str


@dataclass(frozen=True)
class Assistant:
    id: str
    name: str


LANGUAGES: tuple[Language, ...] = (
    Language("en", "English"),
    Language("id", "Indonesian"),
    Language("ms", "Malay"),
    Language("es", "Spanish"),
    Language("pt", "Portuguese"),
    Language("fr", "French"),
    Language("ar", "Arabic"),
    Language("zh", "Chinese"),
)

LICENSES: tuple[License, ...] = (
    License("CC-BY-4.0", "CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/"),
    License(
        "CC-BY-SA-4.0",
        "CC BY-SA 4.0",
        "https://creativecommons.org/licenses/by-sa/4.0/",
    ),
    License(
        "CC-BY-NC-4.0",
        "CC BY-NC 4.0",
        "https://creativecommons.org/licenses/by-nc/4.0/",
    ),
    License(
        "CC-BY-NC-SA-4.0",
        "CC BY-NC-SA 4.0",
        "https://creativecommons.org/licenses/by-nc-sa/4.0/",
    ),
    License(
        "CC-BY-NC-ND-4.0",
        "CC BY-NC-ND 4.0",
        "https://creativecommons.org/licenses/by-nc-nd/4.0/",
    ),
)

ASSISTANTS: tuple[Assistant, ...] = (
    Assistant("METADATA_EXTRACTION", "Metadata extraction"),
    Assistant("SUBMISSION_CHECK", "Submission check"),
    Assistant("REVIEW_ASSISTANT", "Review assistant"),
    Assistant("DECISION_LETTER_DRAFT", "Decision letter draft"),
    # M2 (SPEC-publishing AI section; journal-setup M2 delta 2)
    Assistant("ABSTRACT_TRANSLATION", "Abstract translation"),
    Assistant("REFERENCE_STRUCTURING", "Reference structuring"),
)

# Fields a journal needs before it can open for submissions (R5).
REQUIRED_TO_OPEN: tuple[str, ...] = (
    "name",
    "short_name",
    "publisher",
    "contact_email",
    "primary_language",
    "default_license",
)
