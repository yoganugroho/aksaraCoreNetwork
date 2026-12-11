"""
ActionToken — a single-use link in an email (SPEC-notifications R2).

Only the SHA-256 hash of the token is stored; the raw token exists only in
the email and in what issue_action_token returns.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ActionToken(Base):
    __tablename__ = "action_tokens"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_action_tokens_token_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # e.g. review_invitation, coauthor_confirmation
    purpose: Mapped[str] = mapped_column(String(64), nullable=False)
    # The thing the link acts on (invitation id, author id, ...)
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    # Who it was issued to
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    def __repr__(self) -> str:
        return f"<ActionToken {self.purpose} subject={self.subject_id}>"
