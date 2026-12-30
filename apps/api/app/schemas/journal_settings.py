from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models.journal import BlindMode, SiteFont, SiteTemplate
from app.schemas.apc_settings import PublicApc
from app.schemas.journal_site import PublicBoardMember, PublicIndexer, PublicSite
from app.schemas.publisher import JournalPublisher


class JournalSettings(BaseModel):
    """Everything a journal's staff can read (SPEC-journal-setup R1–R5)."""

    id: UUID
    name: str
    scope: str | None
    review_guidelines: str | None
    short_name: str
    description: str | None
    publisher: str | None
    issn_print: str | None
    issn_online: str | None
    contact_email: str | None
    author_guidelines: str | None
    primary_language: str | None
    other_languages: list[str]
    default_license: str | None
    blind_mode: BlindMode
    reviewers_per_paper: int
    review_days: int
    allow_suggested_reviewers: bool
    require_coauthor_confirmation: bool
    open_for_submissions: bool
    ai_enabled: bool
    allowed_assistants: list[str]
    allowed_providers: list[str]
    ai_local_only: bool
    author_disclosure_required: bool
    author_consent_required: bool
    site_template: SiteTemplate
    site_font: SiteFont
    site_accent: str | None
    custom_domain: str | None

    model_config = ConfigDict(from_attributes=True)


class JournalSettingsUpdate(BaseModel):
    """
    PATCH body: only the fields sent change. Values are checked by the
    journal-setup service, which names each bad field in one problem.
    """

    name: str | None = None
    scope: str | None = None
    review_guidelines: str | None = None
    short_name: str | None = None
    description: str | None = None
    publisher: str | None = None
    issn_print: str | None = None
    issn_online: str | None = None
    contact_email: str | None = None
    author_guidelines: str | None = None
    primary_language: str | None = None
    other_languages: list[str] | None = None
    default_license: str | None = None
    blind_mode: str | None = None
    reviewers_per_paper: int | None = None
    review_days: int | None = None
    allow_suggested_reviewers: bool | None = None
    require_coauthor_confirmation: bool | None = None
    open_for_submissions: bool | None = None
    ai_enabled: bool | None = None
    allowed_assistants: list[str] | None = None
    allowed_providers: list[str] | None = None
    ai_local_only: bool | None = None
    author_disclosure_required: bool | None = None
    author_consent_required: bool | None = None
    site_template: str | None = None
    site_font: str | None = None
    site_accent: str | None = None
    custom_domain: str | None = None

    model_config = ConfigDict(extra="forbid")


class PublicAssistant(BaseModel):
    id: str
    name: str


class PublicAIPolicy(BaseModel):
    """
    The AI policy as authors and visitors see it. Assistants and providers
    are listed only while AI is on; providers only when manuscripts may
    leave the site.
    """

    ai_enabled: bool
    assistants: list[PublicAssistant]
    local_only: bool
    providers: list[str]
    author_disclosure_required: bool
    author_consent_required: bool
    summary: list[str]


class PublicLicense(BaseModel):
    id: str
    name: str
    url: str


class OpenJournal(BaseModel):
    """GET /public/journals: a journal an author can submit to right now."""

    name: str
    short_name: str
    description: str | None
    publisher: str | None


class PublicJournal(BaseModel):
    """
    GET /public/journals/{short_name} (SPEC-journal-setup R6, criterion 5):
    exactly these fields. No id, members, keys, review guidelines (AI
    context for reviewers) or internal toggles; the only email is the
    contact email.
    """

    name: str
    short_name: str
    description: str | None
    scope: str | None
    publisher: str | None
    issn_print: str | None
    issn_online: str | None
    contact_email: str | None
    author_guidelines: str | None
    primary_language: str | None
    other_languages: list[str]
    license: PublicLicense | None
    blind_mode: BlindMode
    review_days: int
    ai_policy: PublicAIPolicy
    open_for_submissions: bool
    site: PublicSite
    board: list[PublicBoardMember]
    indexers: list[PublicIndexer]
    custom_domain: str | None
    has_issues: bool
    published_by: JournalPublisher | None  # the install's publisher, for the footer
    apc: PublicApc | None  # APC prices and how to pay; None when not set
