"""
The AI ledger (SPEC-ai-gateway R4): one row per call attempt, written by the
gateway whether it succeeded, failed or was refused.

Rows hold ids, not foreign keys (domain-model decision 5): deleting a
manuscript, job or journal never touches the ledger. A trigger refuses
deletes and any update except the human disposition; the same trigger is
attached here so create_all-built test databases match migrated ones.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    DDL,
    CheckConstraint,
    DateTime,
    Enum,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    event,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.domain_event import ActorType


class Audience(str, enum.Enum):
    """Who will see the output."""

    STAFF = "STAFF"
    AUTHOR = "AUTHOR"
    REVIEWER = "REVIEWER"
    OWNER = "OWNER"  # personal mode


class AIRunStatus(str, enum.Enum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    REFUSED = "REFUSED"


class KeySource(str, enum.Enum):
    JOURNAL = "JOURNAL"
    USER = "USER"


class Disposition(str, enum.Enum):
    PENDING = "PENDING"
    KEPT = "KEPT"
    EDITED = "EDITED"
    DISCARDED = "DISCARDED"


def _enum(cls: type[enum.Enum]) -> Enum:
    return Enum(cls, native_enum=False, length=10)


class AIRun(Base):
    __tablename__ = "ai_runs"
    __table_args__ = (
        CheckConstraint(
            "audience IN ('STAFF', 'AUTHOR', 'REVIEWER', 'OWNER')",
            name="ck_ai_runs_audience",
        ),
        CheckConstraint(
            "requester_type IN ('USER', 'SYSTEM', 'AGENT')",
            name="ck_ai_runs_requester_type",
        ),
        CheckConstraint(
            "status IN ('SUCCEEDED', 'FAILED', 'REFUSED')", name="ck_ai_runs_status"
        ),
        CheckConstraint(
            "key_source IS NULL OR key_source IN ('JOURNAL', 'USER')",
            name="ck_ai_runs_key_source",
        ),
        CheckConstraint(
            "disposition IN ('PENDING', 'KEPT', 'EDITED', 'DISCARDED')",
            name="ck_ai_runs_disposition",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    # What and for whom
    assistant: Mapped[str] = mapped_column(String(50), nullable=False)
    journal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    manuscript_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    input_file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    # The reviews a run read, by id (a decision-letter draft); never their text
    input_review_ids: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    audience: Mapped[Audience] = mapped_column(_enum(Audience), nullable=False)
    requester_type: Mapped[ActorType] = mapped_column(_enum(ActorType), nullable=False)
    requester_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )

    # How (never the key itself)
    provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    key_source: Mapped[KeySource | None] = mapped_column(
        _enum(KeySource), nullable=True
    )
    prompt_template_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_template_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # SHA-256 of the exact request sent; the input itself isn't stored
    input_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Result
    status: Mapped[AIRunStatus] = mapped_column(_enum(AIRunStatus), nullable=False)
    # A refusal reason or an error code
    reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    tokens_in: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_out: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )  # None for embeddings

    # Human disposition: the only part of a row that changes
    disposition: Mapped[Disposition] = mapped_column(
        _enum(Disposition),
        nullable=False,
        default=Disposition.PENDING,
        server_default=Disposition.PENDING.value,
    )
    disposition_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    disposition_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    def __repr__(self) -> str:
        return f"<AIRun {self.id} {self.assistant} {self.status}>"


Index("ix_ai_runs_created_at", AIRun.created_at)


# Keep in sync with migration 5cbb3f1618a7. Personal-mode (OWNER) rows may be
# deleted, with their owner's account (SPEC-identity R5).
GUARD_FUNCTION = DDL(
    """
CREATE OR REPLACE FUNCTION ai_runs_guard() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.audience = 'OWNER' THEN
            RETURN OLD;
        END IF;
        RAISE EXCEPTION 'ai_runs rows are never deleted, except personal (OWNER) rows; only the disposition can change';
    END IF;
    IF (to_jsonb(NEW) - ARRAY['disposition', 'disposition_by', 'disposition_at', 'updated_at'])
       IS DISTINCT FROM
       (to_jsonb(OLD) - ARRAY['disposition', 'disposition_by', 'disposition_at', 'updated_at'])
    THEN
        RAISE EXCEPTION 'ai_runs: only the disposition can change';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""
)
GUARD_TRIGGER = DDL(
    "CREATE TRIGGER ai_runs_guard BEFORE UPDATE OR DELETE ON ai_runs"
    " FOR EACH ROW EXECUTE FUNCTION ai_runs_guard()"
)
event.listen(AIRun.__table__, "after_create", GUARD_FUNCTION)
event.listen(AIRun.__table__, "after_create", GUARD_TRIGGER)
event.listen(
    AIRun.__table__, "after_drop", DDL("DROP FUNCTION IF EXISTS ai_runs_guard()")
)
