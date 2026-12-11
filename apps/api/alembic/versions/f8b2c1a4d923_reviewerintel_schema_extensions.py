"""reviewerintel schema extensions

Revision ID: f8b2c1a4d923
Revises: e74a8b19330a
Create Date: 2026-06-22 15:50:00.000000

Adds columns needed by the multi-agent orchestrator, HITL router,
KB ingestion, and reviewer memory APIs.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f8b2c1a4d923'
down_revision: Union[str, Sequence[str], None] = 'e74a8b19330a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── review_comments: add columns for multi-agent orchestrator ─────────
    op.add_column("review_comments",
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("review_comments",
        sa.Column("agent_name", sa.String(length=100), nullable=True))
    op.add_column("review_comments",
        sa.Column("comment_type", sa.String(length=50), server_default="major", nullable=False))
    op.add_column("review_comments",
        sa.Column("section", sa.String(length=200), nullable=True))
    op.add_column("review_comments",
        sa.Column("content", sa.Text(), nullable=True))
    op.add_column("review_comments",
        sa.Column("evidence_quote", sa.Text(), nullable=True))
    op.add_column("review_comments",
        sa.Column("is_actionable", sa.Boolean(), server_default="true", nullable=False))
    op.add_column("review_comments",
        sa.Column("reviewer_note", sa.Text(), nullable=True))

    op.create_index("ix_review_comments_job_id", "review_comments", ["job_id"])
    op.create_index("ix_review_comments_agent_name", "review_comments", ["agent_name"])

    # ── reviewer_knowledge_base: add owner-scoped columns ─────────────────
    op.add_column("reviewer_knowledge_base",
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("reviewer_knowledge_base",
        sa.Column("name", sa.String(length=255), nullable=True))
    op.add_column("reviewer_knowledge_base",
        sa.Column("source_type", sa.String(length=100), server_default="upload", nullable=True))
    op.add_column("reviewer_knowledge_base",
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False))
    op.add_column("reviewer_knowledge_base",
        sa.Column("description", sa.Text(), nullable=True))

    op.create_index("ix_reviewer_knowledge_base_owner_id", "reviewer_knowledge_base", ["owner_id"])
    op.create_foreign_key(
        "fk_reviewer_kb_owner_id", "reviewer_knowledge_base",
        "users", ["owner_id"], ["id"], ondelete="CASCADE",
    )

    # ── reviewer_knowledge_base_chunks: add columns for ingestion service ──
    op.add_column("reviewer_knowledge_base_chunks",
        sa.Column("kb_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("reviewer_knowledge_base_chunks",
        sa.Column("content", sa.Text(), nullable=True))
    op.add_column("reviewer_knowledge_base_chunks",
        sa.Column("content_hash", sa.String(length=64), nullable=True))
    op.add_column("reviewer_knowledge_base_chunks",
        sa.Column("token_count", sa.Integer(), nullable=True))

    # ── reviewer_memory: add columns for memory API ──────────────────────
    op.add_column("reviewer_memory",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("reviewer_memory",
        sa.Column("memory_type", sa.String(length=100), nullable=True))
    op.add_column("reviewer_memory",
        sa.Column("content", sa.Text(), nullable=True))
    op.add_column("reviewer_memory",
        sa.Column("tags", postgresql.JSONB(), nullable=True))
    op.add_column("reviewer_memory",
        sa.Column("importance", sa.Integer(), server_default="5", nullable=False))

    op.create_foreign_key(
        "fk_reviewer_memory_user_id", "reviewer_memory",
        "users", ["user_id"], ["id"], ondelete="CASCADE",
    )


def downgrade() -> None:
    # ── reviewer_memory ──
    op.drop_constraint("fk_reviewer_memory_user_id", "reviewer_memory", type_="foreignkey")
    op.drop_column("reviewer_memory", "importance")
    op.drop_column("reviewer_memory", "tags")
    op.drop_column("reviewer_memory", "content")
    op.drop_column("reviewer_memory", "memory_type")
    op.drop_column("reviewer_memory", "user_id")

    # ── reviewer_knowledge_base_chunks ──
    op.drop_column("reviewer_knowledge_base_chunks", "token_count")
    op.drop_column("reviewer_knowledge_base_chunks", "content_hash")
    op.drop_column("reviewer_knowledge_base_chunks", "content")
    op.drop_column("reviewer_knowledge_base_chunks", "kb_id")

    # ── reviewer_knowledge_base ──
    op.drop_constraint("fk_reviewer_kb_owner_id", "reviewer_knowledge_base", type_="foreignkey")
    op.drop_index("ix_reviewer_knowledge_base_owner_id", "reviewer_knowledge_base")
    op.drop_column("reviewer_knowledge_base", "description")
    op.drop_column("reviewer_knowledge_base", "is_active")
    op.drop_column("reviewer_knowledge_base", "source_type")
    op.drop_column("reviewer_knowledge_base", "name")
    op.drop_column("reviewer_knowledge_base", "owner_id")

    # ── review_comments ──
    op.drop_index("ix_review_comments_agent_name", "review_comments")
    op.drop_index("ix_review_comments_job_id", "review_comments")
    op.drop_column("review_comments", "reviewer_note")
    op.drop_column("review_comments", "is_actionable")
    op.drop_column("review_comments", "evidence_quote")
    op.drop_column("review_comments", "content")
    op.drop_column("review_comments", "section")
    op.drop_column("review_comments", "comment_type")
    op.drop_column("review_comments", "agent_name")
    op.drop_column("review_comments", "job_id")
