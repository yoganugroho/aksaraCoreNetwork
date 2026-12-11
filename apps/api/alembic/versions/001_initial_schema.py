"""Initial schema: users, journal_memberships, manuscripts, ai_jobs, ai_provider_configs

Revision ID: 001_initial_schema
Revises: 
Create Date: 2026-06-20
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # Enums (created first — tables reference them)
    # ------------------------------------------------------------------
    role_enum = postgresql.ENUM(
        "SUPER_ADMIN",
        "PUBLISHER_ADMIN",
        "JOURNAL_MANAGER",
        "EDITOR_IN_CHIEF",
        "ASSOCIATE_EDITOR",
        "REVIEWER",
        "AUTHOR",
        name="role_enum",
    )
    role_enum.create(op.get_bind(), checkfirst=True)

    manuscript_status_enum = postgresql.ENUM(
        "UPLOADED",
        "PROCESSING",
        "REVIEWED",
        "FAILED",
        name="manuscript_status_enum",
    )
    manuscript_status_enum.create(op.get_bind(), checkfirst=True)

    ai_job_type_enum = postgresql.ENUM(
        "METADATA_EXTRACT",
        "FULL_REVIEW",
        "TRIAGE",
        "REVIEWER_MATCH",
        name="ai_job_type_enum",
    )
    ai_job_type_enum.create(op.get_bind(), checkfirst=True)

    ai_job_status_enum = postgresql.ENUM(
        "PENDING",
        "RUNNING",
        "SUCCESS",
        "FAILED",
        "CANCELLED",
        name="ai_job_status_enum",
    )
    ai_job_status_enum.create(op.get_bind(), checkfirst=True)

    # ------------------------------------------------------------------
    # Table: users
    # ------------------------------------------------------------------
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("hashed_password", sa.Text, nullable=False),
        sa.Column("full_name", sa.String(255), nullable=False),
        sa.Column("orcid_id", sa.String(50), nullable=True),
        sa.Column("affiliation", sa.String(500), nullable=True),
        sa.Column(
            "expertise_keywords",
            postgresql.ARRAY(sa.Text),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("is_verified", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_users_id", "users", ["id"], unique=False)
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    # ------------------------------------------------------------------
    # Table: journal_memberships
    # ------------------------------------------------------------------
    op.create_table(
        "journal_memberships",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("journal_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "role",
            postgresql.ENUM(
                "SUPER_ADMIN",
                "PUBLISHER_ADMIN",
                "JOURNAL_MANAGER",
                "EDITOR_IN_CHIEF",
                "ASSOCIATE_EDITOR",
                "REVIEWER",
                "AUTHOR",
                name="role_enum",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "ix_journal_memberships_id", "journal_memberships", ["id"], unique=False
    )
    op.create_index(
        "ix_journal_memberships_journal_id",
        "journal_memberships",
        ["journal_id"],
        unique=False,
    )
    op.create_index(
        "ix_journal_memberships_user_id",
        "journal_memberships",
        ["user_id"],
        unique=False,
    )

    # ------------------------------------------------------------------
    # Table: manuscripts
    # ------------------------------------------------------------------
    op.create_table(
        "manuscripts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(500), nullable=True),
        sa.Column("abstract", sa.Text, nullable=True),
        sa.Column("file_path", sa.String(1000), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("file_size_bytes", sa.Integer, nullable=True),
        sa.Column(
            "status",
            postgresql.ENUM(
                "UPLOADED",
                "PROCESSING",
                "REVIEWED",
                "FAILED",
                name="manuscript_status_enum",
                create_type=False,
            ),
            nullable=False,
            server_default="UPLOADED",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_manuscripts_id", "manuscripts", ["id"], unique=False)
    op.create_index("ix_manuscripts_owner_id", "manuscripts", ["owner_id"], unique=False)

    # ------------------------------------------------------------------
    # Table: ai_jobs
    # ------------------------------------------------------------------
    op.create_table(
        "ai_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "manuscript_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("manuscripts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "job_type",
            postgresql.ENUM(
                "METADATA_EXTRACT",
                "FULL_REVIEW",
                "TRIAGE",
                "REVIEWER_MATCH",
                name="ai_job_type_enum",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            postgresql.ENUM(
                "PENDING",
                "RUNNING",
                "SUCCESS",
                "FAILED",
                "CANCELLED",
                name="ai_job_status_enum",
                create_type=False,
            ),
            nullable=False,
            server_default="PENDING",
        ),
        sa.Column("provider", sa.String(50), nullable=True),
        sa.Column("model", sa.String(100), nullable=True),
        sa.Column("result", postgresql.JSONB, nullable=True),
        sa.Column("cost_tokens_input", sa.Integer, nullable=True),
        sa.Column("cost_tokens_output", sa.Integer, nullable=True),
        sa.Column("error_message", sa.String(2000), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_ai_jobs_id", "ai_jobs", ["id"], unique=False)
    op.create_index("ix_ai_jobs_manuscript_id", "ai_jobs", ["manuscript_id"], unique=False)

    # ------------------------------------------------------------------
    # Table: ai_provider_configs
    # ------------------------------------------------------------------
    op.create_table(
        "ai_provider_configs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(50), nullable=False),
        sa.Column("encrypted_api_key", sa.Text, nullable=False),
        sa.Column("base_url", sa.String(500), nullable=True),
        sa.Column("preferred_model", sa.String(100), nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "ix_ai_provider_configs_id", "ai_provider_configs", ["id"], unique=False
    )
    op.create_index(
        "ix_ai_provider_configs_owner_id",
        "ai_provider_configs",
        ["owner_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("ai_provider_configs")
    op.drop_table("ai_jobs")
    op.drop_table("manuscripts")
    op.drop_table("journal_memberships")
    op.drop_table("users")

    # Drop enums
    postgresql.ENUM(name="ai_job_status_enum").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="ai_job_type_enum").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="manuscript_status_enum").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="role_enum").drop(op.get_bind(), checkfirst=True)
