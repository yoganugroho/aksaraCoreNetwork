"""notifications and action tokens

Revision ID: c4f1a8e2b9d3
Revises: b7e2d9a41c06
Create Date: 2026-11-09 12:00:00.000000

SPEC-notifications R2:

- notifications: one row per message (in-app bell + email delivery status),
  with the email_status_enum type and the bell index
  (user_id, read_at, created_at DESC)
- action_tokens: single-use email links; only the SHA-256 hash is stored,
  unique

Downgrade drops both tables and the enum type.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c4f1a8e2b9d3"
down_revision: Union[str, Sequence[str], None] = "b7e2d9a41c06"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EMAIL_STATUS = ("PENDING", "SENT", "FAILED", "SKIPPED")


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    ]


def upgrade() -> None:
    postgresql.ENUM(*EMAIL_STATUS, name="email_status_enum").create(
        op.get_bind(), checkfirst=True
    )

    op.create_table(
        "notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("recipient_email", sa.String(255), nullable=False),
        sa.Column("type", sa.String(64), nullable=False),
        sa.Column(
            "journal_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("journals.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("link_path", sa.String(500), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "email_status",
            postgresql.ENUM(*EMAIL_STATUS, name="email_status_enum", create_type=False),
            nullable=False,
        ),
        sa.Column("email_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("email_last_error", sa.String(500), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
    )
    op.create_index(
        "ix_notifications_bell",
        "notifications",
        ["user_id", "read_at", sa.text("created_at DESC")],
    )

    op.create_table(
        "action_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("purpose", sa.String(64), nullable=False),
        sa.Column("subject_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("token_hash", name="uq_action_tokens_token_hash"),
    )


def downgrade() -> None:
    op.drop_table("action_tokens")
    op.drop_index("ix_notifications_bell", table_name="notifications")
    op.drop_table("notifications")
    op.execute("DROP TYPE IF EXISTS email_status_enum")
