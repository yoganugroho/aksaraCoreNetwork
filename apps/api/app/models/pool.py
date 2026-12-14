"""
The reviewer pool connection (SPEC-pool-connector; task PC1): ARN's address,
each journal's ARN key, the jobs this install posted to ARN, and the ARN
events already handled. Behind `feature_reviewer_pool`.

This module holds no money: a fee is a number to display, and a free job
has none. Keys and webhook
secrets are encrypted with ENCRYPTION_KEY (app/core/secrets.py) and never
returned.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PoolSettings(Base):
    """One row: where ARN is. It holds no key (R1)."""

    __tablename__ = "pool_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_pool_settings_one_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    arn_base_url: Mapped[str] = mapped_column(String(500), nullable=False)


class ConnectionStatus(str, enum.Enum):
    CONNECTED = "CONNECTED"
    # Past jobs stay, read-only (R1)
    DISCONNECTED = "DISCONNECTED"


class JournalPoolConnection(Base):
    """A journal's key and webhook secret, issued by its ARN account (R1).
    Journals on one install can belong to different ARN accounts."""

    __tablename__ = "journal_pool_connections"
    __table_args__ = (
        CheckConstraint(
            "status IN ('CONNECTED', 'DISCONNECTED')",
            name="ck_journal_pool_connections_status",
        ),
    )

    journal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="CASCADE"),
        primary_key=True,
    )
    key_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    webhook_secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    # The only part of the key ever shown
    key_last4: Mapped[str] = mapped_column(String(4), nullable=False)
    status: Mapped[str] = mapped_column(
        String(12),
        nullable=False,
        default=ConnectionStatus.CONNECTED.value,
        server_default=ConnectionStatus.CONNECTED.value,
    )
    last_success_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    connected_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # The last ARN event id polling handled: `after` in ARN's event queue (R6)
    poll_cursor: Mapped[str | None] = mapped_column(String(40), nullable=True)


class PoolJobStatus(str, enum.Enum):
    """As ARN reports it (pool-api.yaml Job.status)."""

    OPEN = "OPEN"
    AWAITING_FUNDING = "AWAITING_FUNDING"
    FUNDED = "FUNDED"
    # A free job (contract 0.2.0): confirmed, then accepted by the reviewer
    AWAITING_ACCEPTANCE = "AWAITING_ACCEPTANCE"
    ACCEPTED = "ACCEPTED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    DONE = "DONE"


_JOB_STATUSES = ", ".join(f"'{s.value}'" for s in PoolJobStatus)


class PoolJob(Base):
    """A job posted to ARN from a review round (R2). Its id is the ARN job
    id, made here, so posting again is idempotent. The listing columns are
    exactly what was sent (`schemas_listing.py`)."""

    __tablename__ = "pool_jobs"
    __table_args__ = (
        CheckConstraint(f"status IN ({_JOB_STATUSES})", name="ck_pool_jobs_status"),
        # A free job has no fee; a paid one always does
        CheckConstraint(
            "(free AND fee_cents IS NULL)"
            " OR (NOT free AND fee_cents IS NOT NULL AND fee_cents > 0)",
            name="ck_pool_jobs_fee",
        ),
        CheckConstraint("deadline_days >= 1", name="ck_pool_jobs_deadline"),
        Index("ix_pool_jobs_journal_id", "journal_id"),
        Index("ix_pool_jobs_round_id", "round_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    journal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="CASCADE"),
        nullable=False,
    )
    round_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("review_rounds.id", ondelete="CASCADE"),
        nullable=False,
    )
    # The listing (R2)
    field: Mapped[str] = mapped_column(String(40), nullable=False)
    keywords: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    country: Mapped[str] = mapped_column(String(2), nullable=False)
    # The manuscript's language (BCP 47); none on jobs posted before 0.2.0
    language: Mapped[str | None] = mapped_column(String(35), nullable=True)
    # Free (diamond OA): no fee, nothing paid (contract 0.2.0)
    free: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    fee_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    deadline_days: Mapped[int] = mapped_column(Integer, nullable=False)

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=PoolJobStatus.OPEN.value,
        server_default=PoolJobStatus.OPEN.value,
    )
    # The applicant the editor confirmed (R4), as ARN described them
    confirmed_reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    confirmed_orcid: Mapped[str | None] = mapped_column(String(19), nullable=True)
    confirmed_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # ARN's payment page while the job awaits funding, and the deadline (R4)
    pay_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    funding_deadline: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # A free job's deadline for the reviewer to accept
    acceptance_deadline: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    posted_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class PoolEventSeen(Base):
    """An ARN event already handled, by webhook or polling. The primary key
    on ARN's event id makes handling idempotent (R6)."""

    __tablename__ = "pool_events_seen"

    event_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    journal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="CASCADE"),
        nullable=False,
    )
    type: Mapped[str] = mapped_column(String(40), nullable=False)
    handled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
