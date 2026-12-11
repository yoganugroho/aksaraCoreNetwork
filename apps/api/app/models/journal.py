from __future__ import annotations

import enum
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Enum,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class BlindMode(str, enum.Enum):
    # journal-setup stores this per journal, peer-review per round.
    SINGLE_BLIND = "SINGLE_BLIND"
    DOUBLE_BLIND = "DOUBLE_BLIND"


class SiteTemplate(str, enum.Enum):
    # Layout of the public journal page (SPEC-journal-setup R8).
    CLASSIC = "CLASSIC"
    COVER = "COVER"
    MINIMAL = "MINIMAL"


class SiteFont(str, enum.Enum):
    # Curated heading/body pairs; the web app bundles exactly these.
    NEWSREADER_INTER = "NEWSREADER_INTER"
    SOURCE_SERIF_SANS = "SOURCE_SERIF_SANS"
    CRIMSON_ATKINSON = "CRIMSON_ATKINSON"
    PLEX_SERIF_SANS = "PLEX_SERIF_SANS"


_EMPTY_LIST = text("'[]'::jsonb")


class Journal(Base):
    """
    A journal: profile, languages and license, review settings and AI policy
    (SPEC-journal-setup). Other modules read these through the journal-setup
    accessors, not the columns. Review guidelines are AI context.
    """

    __tablename__ = "journals"
    __table_args__ = (
        UniqueConstraint("short_name", name="uq_journals_short_name"),
        UniqueConstraint("custom_domain", name="uq_journals_custom_domain"),
        CheckConstraint(
            "short_name ~ '^[a-z0-9-]{2,20}$'", name="ck_journals_short_name_format"
        ),
        CheckConstraint(
            "blind_mode IN ('SINGLE_BLIND', 'DOUBLE_BLIND')",
            name="ck_journals_blind_mode",
        ),
        CheckConstraint(
            "reviewers_per_paper BETWEEN 1 AND 5",
            name="ck_journals_reviewers_per_paper_range",
        ),
        CheckConstraint(
            "review_days BETWEEN 7 AND 90", name="ck_journals_review_days_range"
        ),
        CheckConstraint(
            "site_template IN ('CLASSIC', 'COVER', 'MINIMAL')",
            name="ck_journals_site_template",
        ),
        CheckConstraint(
            "site_font IN ('NEWSREADER_INTER', 'SOURCE_SERIF_SANS',"
            " 'CRIMSON_ATKINSON', 'PLEX_SERIF_SANS')",
            name="ck_journals_site_font",
        ),
        CheckConstraint(
            "site_accent ~ '^#[0-9a-f]{6}$'", name="ck_journals_site_accent"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    scope: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    review_guidelines: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # Profile (R1). A journal created without a short name gets a placeholder.
    short_name: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=text("'journal-' || substr(md5(random()::text), 1, 8)"),
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    publisher: Mapped[str | None] = mapped_column(String(255), nullable=True)
    issn_print: Mapped[str | None] = mapped_column(String(9), nullable=True)
    issn_online: Mapped[str | None] = mapped_column(String(9), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    author_guidelines: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Languages and license (R2)
    primary_language: Mapped[str | None] = mapped_column(String(35), nullable=True)
    other_languages: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=_EMPTY_LIST
    )
    default_license: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # Review settings (R3)
    blind_mode: Mapped[BlindMode] = mapped_column(
        Enum(BlindMode, native_enum=False, length=20),
        nullable=False,
        server_default=BlindMode.DOUBLE_BLIND.value,
    )
    reviewers_per_paper: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="2"
    )
    review_days: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="21"
    )
    allow_suggested_reviewers: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    require_coauthor_confirmation: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )

    # Opening for submissions (R5)
    open_for_submissions: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )

    # AI policy (R4)
    ai_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    allowed_assistants: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=_EMPTY_LIST
    )
    allowed_providers: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=_EMPTY_LIST
    )
    ai_local_only: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    author_disclosure_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )
    author_consent_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )

    # Public site branding (R8). Logo and cover live in journal_assets.
    site_template: Mapped[SiteTemplate] = mapped_column(
        Enum(SiteTemplate, native_enum=False, length=20),
        nullable=False,
        server_default=SiteTemplate.CLASSIC.value,
    )
    site_font: Mapped[SiteFont] = mapped_column(
        Enum(SiteFont, native_enum=False, length=30),
        nullable=False,
        server_default=SiteFont.NEWSREADER_INTER.value,
    )
    # "#rrggbb"; null uses the platform's brand colour.
    site_accent: Mapped[str | None] = mapped_column(String(7), nullable=True)
    # Host the journal's public page is also served on (R10), e.g.
    # "journal.university.edu". DNS and the proxy are the operator's job.
    custom_domain: Mapped[str | None] = mapped_column(String(253), nullable=True)

    def __repr__(self) -> str:
        return f"<Journal id={self.id} name={self.name}>"
