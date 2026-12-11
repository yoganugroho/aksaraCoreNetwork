"""
CopyeditRound, CopyeditSkip and Proof — production after acceptance
(SPEC-production R1, R2, R4; tasks/production T2, T3).

A copyedit round is `OPEN` until the author answers; a proof is `REQUESTED`,
then `AUTHOR_APPROVED` (waiting for the editor), `CORRECTIONS_SENT` or
`SIGNED_OFF`. One open round and one unfinished proof per manuscript. Once
answered (a round) or finished (a proof) the row's content is never changed:
a trigger refuses it. The user columns may still go to NULL when a user is
deleted, and deleting the manuscript still cascades.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    DDL,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _user_fk() -> Mapped[uuid.UUID | None]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


def _file_fk(nullable: bool) -> Mapped:
    return mapped_column(UUID(as_uuid=True), ForeignKey("files.id"), nullable=nullable)


def _filled(column: str) -> str:
    return f"({column} IS NOT NULL AND btrim({column}) <> '')"


class CopyeditRound(Base):
    __tablename__ = "copyedit_rounds"
    __table_args__ = (
        CheckConstraint(
            "status IN ('OPEN', 'APPROVED', 'CHANGES_REQUESTED')",
            name="ck_copyedit_rounds_status",
        ),
        CheckConstraint("number > 0", name="ck_copyedit_rounds_number"),
        CheckConstraint(
            "(status = 'OPEN') = (answered_at IS NULL)",
            name="ck_copyedit_rounds_answered",
        ),
        CheckConstraint(
            f"status <> 'CHANGES_REQUESTED' OR {_filled('answer_note')}",
            name="ck_copyedit_rounds_changes_need_a_note",
        ),
        CheckConstraint(
            "author_file_id IS NULL OR status = 'CHANGES_REQUESTED'",
            name="ck_copyedit_rounds_author_file",
        ),
        UniqueConstraint(
            "manuscript_id", "number", name="uq_copyedit_rounds_manuscript_number"
        ),
        # One open round at a time (R2)
        Index(
            "uq_copyedit_rounds_one_open",
            "manuscript_id",
            unique=True,
            postgresql_where=text("status = 'OPEN'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    manuscript_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("manuscripts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # The accepted version (R1)
    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("manuscript_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="OPEN", server_default="OPEN"
    )
    editor_file_id: Mapped[uuid.UUID] = _file_fk(nullable=False)
    editor_note: Mapped[str] = mapped_column(Text, nullable=False)
    sent_by: Mapped[uuid.UUID | None] = _user_fk()
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    answered_by: Mapped[uuid.UUID | None] = _user_fk()
    answered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    answer_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The author's own corrected file, with a request for changes
    author_file_id: Mapped[uuid.UUID | None] = _file_fk(nullable=True)
    # The one reminder to the author (R5); not content, so the trigger ignores it
    reminded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class CopyeditSkip(Base):
    """Why the editor went straight to production (R1). One per manuscript;
    the event carries ids only, so the note lives here."""

    __tablename__ = "copyedit_skips"
    __table_args__ = (CheckConstraint(_filled("note"), name="ck_copyedit_skips_note"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    manuscript_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("manuscripts.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    note: Mapped[str] = mapped_column(Text, nullable=False)
    skipped_by: Mapped[uuid.UUID | None] = _user_fk()
    skipped_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Proof(Base):
    __tablename__ = "proofs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('REQUESTED', 'AUTHOR_APPROVED', 'CORRECTIONS_SENT',"
            " 'SIGNED_OFF')",
            name="ck_proofs_status",
        ),
        CheckConstraint(
            "status <> 'REQUESTED' OR author_answered_at IS NULL",
            name="ck_proofs_requested_has_no_answer",
        ),
        CheckConstraint(
            "status NOT IN ('AUTHOR_APPROVED', 'CORRECTIONS_SENT')"
            " OR author_answered_at IS NOT NULL",
            name="ck_proofs_answer_has_a_time",
        ),
        CheckConstraint(
            f"status <> 'CORRECTIONS_SENT' OR {_filled('author_note')}",
            name="ck_proofs_corrections_need_a_note",
        ),
        CheckConstraint(
            "author_file_id IS NULL OR status = 'CORRECTIONS_SENT'",
            name="ck_proofs_author_file",
        ),
        CheckConstraint(
            "(status = 'SIGNED_OFF') = (signed_off_at IS NOT NULL)",
            name="ck_proofs_signed_off",
        ),
        # Without the author's answer only with a reason (decision 2)
        CheckConstraint(
            "status <> 'SIGNED_OFF' OR author_answered_at IS NOT NULL"
            f" OR {_filled('override_reason')}",
            name="ck_proofs_override_needs_a_reason",
        ),
        CheckConstraint(
            "override_reason IS NULL"
            " OR (status = 'SIGNED_OFF' AND author_answered_at IS NULL)",
            name="ck_proofs_override_only_without_answer",
        ),
        # One proof waiting for the author or the editor (R4)
        Index(
            "uq_proofs_one_unfinished",
            "manuscript_id",
            unique=True,
            postgresql_where=text("status IN ('REQUESTED', 'AUTHOR_APPROVED')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    manuscript_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("manuscripts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    galley_file_id: Mapped[uuid.UUID] = _file_fk(nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="REQUESTED", server_default="REQUESTED"
    )
    requested_by: Mapped[uuid.UUID | None] = _user_fk()
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    author_answered_by: Mapped[uuid.UUID | None] = _user_fk()
    author_answered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    author_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    author_file_id: Mapped[uuid.UUID | None] = _file_fk(nullable=True)
    signed_off_by: Mapped[uuid.UUID | None] = _user_fk()
    signed_off_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reminded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


# Keep in sync with the production migration. Only content changes are
# refused: user columns may still be set to NULL by ON DELETE SET NULL.
_ROUND_CONTENT = (
    "manuscript_id, version_id, number, status, editor_file_id, editor_note,"
    " sent_at, answered_at, answer_note, author_file_id"
)
_PROOF_CONTENT = (
    "manuscript_id, galley_file_id, status, requested_at, author_answered_at,"
    " author_note, author_file_id, signed_off_at, override_reason"
)


def _old_new(columns: str) -> str:
    names = [c.strip() for c in columns.split(",")]
    old = ", ".join(f"OLD.{c}" for c in names)
    new = ", ".join(f"NEW.{c}" for c in names)
    return f"({old}) IS DISTINCT FROM ({new})"


TRIGGERS: dict[str, tuple[str, str, str]] = {
    # table: (function, message, WHEN condition)
    "copyedit_rounds": (
        "copyedit_rounds_answered_is_final",
        "copyedit_rounds: an answered round is never changed",
        f"OLD.status <> 'OPEN' AND {_old_new(_ROUND_CONTENT)}",
    ),
    "proofs": (
        "proofs_finished_is_final",
        "proofs: a finished proof is never changed",
        "OLD.status IN ('CORRECTIONS_SENT', 'SIGNED_OFF')"
        f" AND {_old_new(_PROOF_CONTENT)}",
    ),
}


def function_sql(function: str, message: str) -> str:
    return f"""
CREATE OR REPLACE FUNCTION {function}() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '{message}';
END;
$$ LANGUAGE plpgsql
"""


def trigger_sql(table: str, function: str, when: str) -> str:
    return (
        f"CREATE TRIGGER {function} BEFORE UPDATE ON {table}"
        f" FOR EACH ROW WHEN ({when}) EXECUTE FUNCTION {function}()"
    )


for _model in (CopyeditRound, Proof):
    _table = _model.__table__
    _function, _message, _when = TRIGGERS[_table.name]
    event.listen(_table, "after_create", DDL(function_sql(_function, _message)))
    event.listen(
        _table, "after_create", DDL(trigger_sql(_table.name, _function, _when))
    )
    event.listen(_table, "after_drop", DDL(f"DROP FUNCTION IF EXISTS {_function}()"))
