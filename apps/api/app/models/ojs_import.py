"""
ImportRun and ImportItem — owned by `ojs-import` (tasks/ojs-import OI1,
SPEC-ojs-import). Only `publishing` writes articles and issues; this module
writes these two tables and nothing else.

    PARSING → READY → IMPORTING → CHECKING → DONE   (any step → FAILED)

An item is the link from one OJS object (an issue or an article) to the row
it became, so a re-run updates instead of duplicating. Deleting that issue or
article is refused while the item exists. `imported_updated_at` is the
article's `updated_at` right after the import wrote it: a later `updated_at`
means it was edited here. `fills` hold OI12's journal-wide defaults (run) and
per-article overrides (item).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _user_ref() -> Mapped[uuid.UUID | None]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


def _fills() -> Mapped[dict]:
    return mapped_column(JSONB, nullable=False, default=dict, server_default="{}")


class ImportRun(Base):
    __tablename__ = "import_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PARSING', 'READY', 'IMPORTING', 'CHECKING', 'DONE', 'FAILED')",
            name="ck_import_runs_status",
        ),
        Index("ix_import_runs_journal", "journal_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    journal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="PARSING", server_default="PARSING"
    )
    # The uploaded export in object storage
    file_key: Mapped[str] = mapped_column(String(512), nullable=False)
    # As found in the export (e.g. "2.4.8", "3.3.0.14"); unknown until parsed
    ojs_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    report: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    fills: Mapped[dict] = _fills()
    created_by: Mapped[uuid.UUID | None] = _user_ref()
    confirmed_by: Mapped[uuid.UUID | None] = _user_ref()
    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ImportItem(Base):
    __tablename__ = "import_items"
    __table_args__ = (
        UniqueConstraint(
            "journal_id", "ojs_type", "ojs_id", name="uq_import_items_ojs_object"
        ),
        CheckConstraint(
            "(ojs_type = 'ISSUE' AND issue_id IS NOT NULL AND article_id IS NULL)"
            " OR (ojs_type = 'ARTICLE' AND article_id IS NOT NULL"
            " AND issue_id IS NULL)",
            name="ck_import_items_target",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    journal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="CASCADE"),
        nullable=False,
    )
    # The run that last touched it
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("import_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    ojs_type: Mapped[str] = mapped_column(String(10), nullable=False)
    ojs_id: Mapped[str] = mapped_column(String(64), nullable=False)
    issue_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="RESTRICT"),
        nullable=True,
    )
    article_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("articles.id", ondelete="RESTRICT"),
        nullable=True,
    )
    ojs_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    imported_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The field-by-field check (OI7); none until checked
    check_result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    fills: Mapped[dict] = _fills()
