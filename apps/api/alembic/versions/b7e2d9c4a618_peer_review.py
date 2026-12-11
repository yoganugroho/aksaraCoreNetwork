"""peer review

Revision ID: b7e2d9c4a618
Revises: a8d3f6c2b519
Create Date: 2026-11-16 20:40:00.000000

SPEC-peer-review, task P1: review rounds (blind mode frozen per round),
assignments (one invitation each), stable reviewer aliases per manuscript,
and reviews (one per assignment).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "b7e2d9c4a618"
down_revision: str | Sequence[str] | None = "a8d3f6c2b519"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)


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


def _user(name: str) -> sa.Column:
    return sa.Column(
        name, UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


def upgrade() -> None:
    op.create_table(
        "review_rounds",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "manuscript_id",
            UUID,
            sa.ForeignKey("manuscripts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "version_id",
            UUID,
            sa.ForeignKey("manuscript_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("blind_mode", sa.String(20), nullable=False),
        sa.Column(
            "review_copy_file_id",
            UUID,
            sa.ForeignKey("files.id", ondelete="SET NULL"),
            nullable=True,
        ),
        _user("started_by"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        _user("closed_by"),
        sa.Column("close_reason", sa.Text(), nullable=True),
        sa.Column("reopened_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("manuscript_id", "number", name="uq_review_rounds_number"),
        sa.CheckConstraint("number >= 1", name="ck_review_rounds_number_positive"),
        sa.CheckConstraint(
            "blind_mode IN ('SINGLE_BLIND', 'DOUBLE_BLIND')",
            name="ck_review_rounds_blind_mode",
        ),
    )

    op.create_table(
        "reviewer_aliases",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "manuscript_id",
            UUID,
            sa.ForeignKey("manuscripts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            UUID,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint(
            "manuscript_id", "user_id", name="uq_reviewer_aliases_user"
        ),
        sa.UniqueConstraint(
            "manuscript_id", "number", name="uq_reviewer_aliases_number"
        ),
        sa.CheckConstraint("number >= 1", name="ck_reviewer_aliases_number_positive"),
    )

    op.create_table(
        "review_assignments",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "round_id",
            UUID,
            sa.ForeignKey("review_rounds.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("invited_email", sa.String(320), nullable=False),
        sa.Column("invited_name", sa.String(300), nullable=False),
        _user("user_id"),
        sa.Column("status", sa.String(10), server_default="INVITED", nullable=False),
        _user("invited_by"),
        sa.Column("invited_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("editor_message", sa.Text(), nullable=True),
        sa.Column("decline_reason", sa.Text(), nullable=True),
        sa.Column("suggested_alternate", sa.Text(), nullable=True),
        sa.Column("reminders_sent", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_reminded_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('INVITED', 'ACCEPTED', 'DECLINED', 'SUBMITTED', 'CANCELLED', 'EXPIRED')",
            name="ck_review_assignments_status",
        ),
        sa.CheckConstraint(
            "reminders_sent >= 0", name="ck_review_assignments_reminders"
        ),
        sa.CheckConstraint(
            "status NOT IN ('ACCEPTED', 'SUBMITTED') OR user_id IS NOT NULL",
            name="ck_review_assignments_user_when_accepted",
        ),
    )
    op.create_index(
        "uq_review_assignments_active_email",
        "review_assignments",
        ["round_id", sa.text("lower(invited_email)")],
        unique=True,
        postgresql_where=sa.text("status IN ('INVITED', 'ACCEPTED', 'SUBMITTED')"),
    )

    op.create_table(
        "reviews",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "assignment_id",
            UUID,
            sa.ForeignKey("review_assignments.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("recommendation", sa.Text(), nullable=True),
        sa.Column("comments_to_author", sa.Text(), nullable=True),
        sa.Column("confidential_comments", sa.Text(), nullable=True),
        sa.Column("answers", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column(
            "assistant_used", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "recommendation IN ('ACCEPT', 'MINOR_REVISION', 'MAJOR_REVISION', 'REJECT')",
            name="ck_reviews_recommendation",
        ),
        sa.CheckConstraint(
            "submitted_at IS NULL OR recommendation IS NOT NULL",
            name="ck_reviews_submitted_has_recommendation",
        ),
    )


def downgrade() -> None:
    op.drop_table("reviews")
    op.drop_index("uq_review_assignments_active_email", table_name="review_assignments")
    op.drop_table("review_assignments")
    op.drop_table("reviewer_aliases")
    op.drop_table("review_rounds")
