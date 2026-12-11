"""
Decision — a decision or a recommendation on a manuscript (SPEC-decisions
R1, R3, R4; task D1).

A decision is a `DRAFT` until it is sent, then frozen: the service has no
path to change a `SENT` row and a trigger refuses it (decision 3). One draft
per manuscript. A handling editor's recommendation is a row with kind
`RECOMMENDATION`. Types and who may send them are in `app/decisions/catalog.py`.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    DDL,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    event,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

TYPES_SQL = "'ACCEPT', 'MINOR_REVISION', 'MAJOR_REVISION', 'REJECT'"


class Decision(Base):
    __tablename__ = "decisions"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('DECISION', 'RECOMMENDATION')", name="ck_decisions_kind"
        ),
        CheckConstraint(f"type IN ({TYPES_SQL})", name="ck_decisions_type"),
        CheckConstraint("status IN ('DRAFT', 'SENT')", name="ck_decisions_status"),
        CheckConstraint(
            "status = 'DRAFT' OR (sent_at IS NOT NULL AND sent_by IS NOT NULL)",
            name="ck_decisions_sent_has_sender",
        ),
        CheckConstraint(
            "revision_due_on IS NULL OR type IN ('MINOR_REVISION', 'MAJOR_REVISION')",
            name="ck_decisions_due_only_for_revisions",
        ),
        # One draft decision per manuscript (R3, criterion 6)
        Index(
            "uq_decisions_one_draft",
            "manuscript_id",
            unique=True,
            postgresql_where=text("status = 'DRAFT' AND kind = 'DECISION'"),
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
    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("manuscript_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Empty when the editor decides on a revision without a new round (R5)
    round_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("review_rounds.id", ondelete="SET NULL"),
        nullable=True,
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="DRAFT", server_default="DRAFT"
    )
    # The letter for a decision, the note for a recommendation
    letter_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    included_review_ids: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    revision_due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # DECISION_ATTACHMENT files, released to the author once sent
    attachment_ids: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    sent_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The AI letter draft whose disposition is recorded at send (D6)
    ai_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_runs.id", ondelete="SET NULL"), nullable=True
    )
    # That draft's letter as filled in, to compare with the letter sent
    ai_letter_text: Mapped[str | None] = mapped_column(Text, nullable=True)


# Keep in sync with the decisions migration. Only UPDATE is refused, so
# deleting a manuscript still cascades.
SENT_IS_FINAL_FUNCTION = DDL(
    """
CREATE OR REPLACE FUNCTION decisions_sent_is_final() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'decisions: a sent decision is never changed';
END;
$$ LANGUAGE plpgsql
"""
)
SENT_IS_FINAL_TRIGGER = DDL(
    "CREATE TRIGGER decisions_sent_is_final BEFORE UPDATE ON decisions"
    " FOR EACH ROW WHEN (OLD.status = 'SENT')"
    " EXECUTE FUNCTION decisions_sent_is_final()"
)
event.listen(Decision.__table__, "after_create", SENT_IS_FINAL_FUNCTION)
event.listen(Decision.__table__, "after_create", SENT_IS_FINAL_TRIGGER)
event.listen(
    Decision.__table__,
    "after_drop",
    DDL("DROP FUNCTION IF EXISTS decisions_sent_is_final()"),
)
