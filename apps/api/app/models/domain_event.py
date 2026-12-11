"""
Domain events and their outbox (SPEC-events R1, R4, R5).

`domain_events` is append-only: a trigger refuses UPDATE and DELETE. The same
trigger is attached here so create_all-built test databases match migrated
ones. `journal_id`, `manuscript_id` and `actor_id` are plain uuids without
foreign keys, so events survive the rows they point to.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    DDL,
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    UniqueConstraint,
    event,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ActorType(str, enum.Enum):
    USER = "USER"
    SYSTEM = "SYSTEM"
    AGENT = "AGENT"  # reserved for M3 agent tokens


class OutboxStatus(str, enum.Enum):
    PENDING = "PENDING"
    DELIVERED = "DELIVERED"
    FAILED = "FAILED"


class DomainEvent(Base):
    __tablename__ = "domain_events"
    __table_args__ = (
        UniqueConstraint("seq", name="uq_domain_events_seq"),
        CheckConstraint(
            "(actor_type = 'SYSTEM') = (actor_id IS NULL)",
            name="ck_domain_events_actor",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Order of writing
    seq: Mapped[int] = mapped_column(BigInteger, Identity(), nullable=False)
    type: Mapped[str] = mapped_column(String(128), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Null for platform events
    journal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    manuscript_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    actor_type: Mapped[ActorType] = mapped_column(
        Enum(ActorType, name="event_actor_type_enum"), nullable=False
    )
    # User id or agent token id; null for SYSTEM
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    # Ids and listed values only (R1)
    payload: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )

    def __repr__(self) -> str:
        return f"<DomainEvent {self.seq} {self.type}>"


Index("ix_domain_events_journal_seq", DomainEvent.journal_id, DomainEvent.seq.desc())
Index("ix_domain_events_manuscript_seq", DomainEvent.manuscript_id, DomainEvent.seq)
Index("ix_domain_events_type", DomainEvent.type)


class EventOutbox(Base):
    __tablename__ = "event_outbox"
    __table_args__ = (
        UniqueConstraint("event_id", "handler", name="uq_event_outbox_event_handler"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("domain_events.id"), nullable=False
    )
    handler: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[OutboxStatus] = mapped_column(
        Enum(OutboxStatus, name="event_outbox_status_enum"),
        nullable=False,
        default=OutboxStatus.PENDING,
        server_default=OutboxStatus.PENDING.value,
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Truncated
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    def __repr__(self) -> str:
        return f"<EventOutbox {self.handler} {self.status}>"


Index("ix_event_outbox_status_next", EventOutbox.status, EventOutbox.next_attempt_at)


# R4: the database refuses UPDATE and DELETE. Keep in sync with the migration.
APPEND_ONLY_FUNCTION = DDL(
    """
CREATE OR REPLACE FUNCTION domain_events_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'domain_events is append-only (%% refused)', TG_OP;
END;
$$ LANGUAGE plpgsql
"""
)
APPEND_ONLY_TRIGGER = DDL(
    "CREATE TRIGGER domain_events_append_only"
    " BEFORE UPDATE OR DELETE ON domain_events"
    " FOR EACH ROW EXECUTE FUNCTION domain_events_append_only()"
)
event.listen(DomainEvent.__table__, "after_create", APPEND_ONLY_FUNCTION)
event.listen(DomainEvent.__table__, "after_create", APPEND_ONLY_TRIGGER)
event.listen(
    DomainEvent.__table__,
    "after_drop",
    DDL("DROP FUNCTION IF EXISTS domain_events_append_only()"),
)
