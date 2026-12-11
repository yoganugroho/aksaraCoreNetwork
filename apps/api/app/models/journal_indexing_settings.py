"""
JournalIndexingSettings — how a journal registers DOIs and pushes to DOAJ
(tasks/indexing X9; m2-domain-model decisions 6 and 7). Owned by `indexing`;
ISSN, publisher and license stay with journal-setup.

Secrets (the Crossref password, the DOAJ key) are stored encrypted with
app/core/secrets.py and never leave the API: responses say only whether one
is set. `doi_counter` is the last `{n}` handed out for a generated suffix
(decision 6), used from X10 on.
"""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

DEFAULT_SUFFIX_PATTERN = "{short_name}.{n}"


class JournalIndexingSettings(Base):
    __tablename__ = "journal_indexing_settings"
    __table_args__ = (
        CheckConstraint(
            r"doi_prefix IS NULL OR doi_prefix ~ '^10\.[0-9]{4,9}$'",
            name="ck_journal_indexing_settings_doi_prefix",
        ),
        CheckConstraint(
            "doi_counter >= 0", name="ck_journal_indexing_settings_counter"
        ),
    )

    journal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="CASCADE"),
        primary_key=True,
    )
    doi_prefix: Mapped[str | None] = mapped_column(String(20), nullable=True)
    doi_suffix_pattern: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        default=DEFAULT_SUFFIX_PATTERN,
        server_default=DEFAULT_SUFFIX_PATTERN,
    )
    doi_counter: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    crossref_depositor_name: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    crossref_depositor_email: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    crossref_username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    crossref_password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Per journal: the key of the DOAJ account that owns it (decision 7)
    doaj_api_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    crossref_auto_deposit: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    doaj_auto_deposit: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
