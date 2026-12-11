"""pool connector

Revision ID: cd1ae84f5a68
Revises: d5a9e3f1c720
Create Date: 2026-11-20 12:00:00.000000

tasks/pool-connector PC1: ARN's address, each journal's ARN key, the jobs
posted to ARN and the ARN events handled; and the two peer-review columns:
an assignment's pool job, and the review that replaced a review.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "cd1ae84f5a68"
down_revision: str | Sequence[str] | None = "d5a9e3f1c720"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            name,
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        )
        for name in ("created_at", "updated_at")
    ]


def upgrade() -> None:
    op.create_table(
        "pool_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("arn_base_url", sa.String(500), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("id = 1", name="ck_pool_settings_one_row"),
    )
    op.create_table(
        "journal_pool_connections",
        sa.Column(
            "journal_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("journals.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("key_encrypted", sa.Text(), nullable=False),
        sa.Column("webhook_secret_encrypted", sa.Text(), nullable=False),
        sa.Column("key_last4", sa.String(4), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="CONNECTED"),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("poll_cursor", sa.String(40), nullable=True),
        sa.Column(
            "connected_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('CONNECTED', 'DISCONNECTED')",
            name="ck_journal_pool_connections_status",
        ),
    )
    op.create_table(
        "pool_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "journal_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("journals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "round_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("review_rounds.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("field", sa.String(40), nullable=False),
        sa.Column("keywords", postgresql.JSONB(), nullable=False),
        sa.Column("country", sa.String(2), nullable=False),
        sa.Column("fee_cents", sa.Integer(), nullable=False),
        sa.Column("deadline_days", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="OPEN"),
        sa.Column(
            "confirmed_reviewer_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
        sa.Column("confirmed_orcid", sa.String(19), nullable=True),
        sa.Column("confirmed_name", sa.String(300), nullable=True),
        sa.Column(
            "confirmed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("pay_url", sa.String(500), nullable=True),
        sa.Column("funding_deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "posted_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('OPEN', 'AWAITING_FUNDING', 'FUNDED', 'EXPIRED',"
            " 'CANCELLED', 'DONE')",
            name="ck_pool_jobs_status",
        ),
        sa.CheckConstraint("fee_cents > 0", name="ck_pool_jobs_fee"),
        sa.CheckConstraint("deadline_days >= 1", name="ck_pool_jobs_deadline"),
    )
    op.create_index("ix_pool_jobs_journal_id", "pool_jobs", ["journal_id"])
    op.create_index("ix_pool_jobs_round_id", "pool_jobs", ["round_id"])
    op.create_table(
        "pool_events_seen",
        sa.Column("event_id", sa.String(40), primary_key=True),
        sa.Column(
            "journal_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("journals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("type", sa.String(40), nullable=False),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
    )
    op.add_column(
        "review_assignments",
        sa.Column(
            "pool_job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("pool_jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_review_assignments_pool_job_id", "review_assignments", ["pool_job_id"]
    )
    op.add_column(
        "review_assignments", sa.Column("revision_reason", sa.Text(), nullable=True)
    )
    op.add_column(
        "reviews",
        sa.Column(
            "replaced_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "reviews.id",
                ondelete="SET NULL",
                deferrable=True,
                initially="DEFERRED",
            ),
            nullable=True,
        ),
    )
    # One current review per assignment, instead of one review (PC7)
    op.drop_constraint("reviews_assignment_id_key", "reviews", type_="unique")
    op.create_index(
        "uq_reviews_current_per_assignment",
        "reviews",
        ["assignment_id"],
        unique=True,
        postgresql_where=sa.text("replaced_by_id IS NULL"),
    )


def downgrade() -> None:
    # Fails while a replaced review exists: there'd be two for one assignment
    op.drop_index("uq_reviews_current_per_assignment", table_name="reviews")
    op.create_unique_constraint(
        "reviews_assignment_id_key", "reviews", ["assignment_id"]
    )
    op.drop_column("reviews", "replaced_by_id")
    op.drop_column("review_assignments", "revision_reason")
    op.drop_index("ix_review_assignments_pool_job_id", table_name="review_assignments")
    op.drop_column("review_assignments", "pool_job_id")
    op.drop_table("pool_events_seen")
    op.drop_index("ix_pool_jobs_round_id", table_name="pool_jobs")
    op.drop_index("ix_pool_jobs_journal_id", table_name="pool_jobs")
    op.drop_table("pool_jobs")
    op.drop_table("journal_pool_connections")
    op.drop_table("pool_settings")
