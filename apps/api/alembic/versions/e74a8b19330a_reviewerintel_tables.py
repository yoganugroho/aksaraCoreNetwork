"""reviewerintel tables

Revision ID: e74a8b19330a
Revises: d5283524060f
Create Date: 2026-06-22 14:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
import pgvector

# revision identifiers, used by Alembic.
revision: str = 'e74a8b19330a'
down_revision: Union[str, Sequence[str], None] = 'd5283524060f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Ensure vector extension is enabled
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # 1. Table: manuscript_sections
    op.create_table(
        "manuscript_sections",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("manuscript_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("type", sa.String(length=100), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("page_start", sa.Integer(), nullable=True),
        sa.Column("page_end", sa.Integer(), nullable=True),
        sa.Column("word_count", sa.Integer(), nullable=True),
        sa.Column("detection_confidence", sa.Float(), nullable=True),
        sa.Column("embedding", pgvector.sqlalchemy.Vector(dim=1536), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["manuscript_id"], ["manuscripts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_manuscript_sections_id", "manuscript_sections", ["id"], unique=False)
    op.create_index("ix_manuscript_sections_manuscript_id", "manuscript_sections", ["manuscript_id"], unique=False)

    # 2. Table: reviewer_knowledge_base
    op.create_table(
        "reviewer_knowledge_base",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("journal_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("file_path", sa.String(length=1000), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["journal_id"], ["journals.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_reviewer_knowledge_base_id", "reviewer_knowledge_base", ["id"], unique=False)
    op.create_index("ix_reviewer_knowledge_base_journal_id", "reviewer_knowledge_base", ["journal_id"], unique=False)

    # 3. Table: reviewer_knowledge_base_chunks
    op.create_table(
        "reviewer_knowledge_base_chunks",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("file_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedding", pgvector.sqlalchemy.Vector(dim=1536), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["file_id"], ["reviewer_knowledge_base.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_reviewer_knowledge_base_chunks_id", "reviewer_knowledge_base_chunks", ["id"], unique=False)
    op.create_index("ix_reviewer_knowledge_base_chunks_file_id", "reviewer_knowledge_base_chunks", ["file_id"], unique=False)

    # 4. Table: domain_frameworks
    op.create_table(
        "domain_frameworks",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("journal_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("reference_standard", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["journal_id"], ["journals.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_domain_frameworks_id", "domain_frameworks", ["id"], unique=False)
    op.create_index("ix_domain_frameworks_journal_id", "domain_frameworks", ["journal_id"], unique=False)
    op.create_index("ix_domain_frameworks_created_by", "domain_frameworks", ["created_by"], unique=False)

    # 5. Table: domain_criteria
    op.create_table(
        "domain_criteria",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("framework_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("severity", sa.String(length=50), server_default="major", nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["framework_id"], ["domain_frameworks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_domain_criteria_id", "domain_criteria", ["id"], unique=False)
    op.create_index("ix_domain_criteria_framework_id", "domain_criteria", ["framework_id"], unique=False)

    # 6. Table: review_comments
    op.create_table(
        "review_comments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("manuscript_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_source", sa.String(length=100), nullable=True),
        sa.Column("comment_text", sa.Text(), nullable=False),
        sa.Column("evidence_section", sa.String(length=200), nullable=True),
        sa.Column("evidence_page", sa.Integer(), nullable=True),
        sa.Column("evidence_quotation", sa.Text(), nullable=True),
        sa.Column("severity", sa.String(length=50), nullable=True),
        sa.Column("confidence_score", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=50), server_default="pending", nullable=False),
        sa.Column("reviewer_notes", sa.Text(), nullable=True),
        sa.Column("edited_text", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["manuscript_id"], ["manuscripts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_review_comments_id", "review_comments", ["id"], unique=False)
    op.create_index("ix_review_comments_manuscript_id", "review_comments", ["manuscript_id"], unique=False)

    # 7. Table: reviewer_actions
    op.create_table(
        "reviewer_actions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("comment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(length=50), nullable=False),
        sa.Column("original_text", sa.Text(), nullable=True),
        sa.Column("edited_text", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["comment_id"], ["review_comments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_reviewer_actions_id", "reviewer_actions", ["id"], unique=False)
    op.create_index("ix_reviewer_actions_user_id", "reviewer_actions", ["user_id"], unique=False)
    op.create_index("ix_reviewer_actions_comment_id", "reviewer_actions", ["comment_id"], unique=False)

    # 8. Table: reviewer_memory
    op.create_table(
        "reviewer_memory",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reviewer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("pattern_type", sa.String(length=100), nullable=False),
        sa.Column("pattern_value", sa.Text(), nullable=False),
        sa.Column("frequency", sa.Integer(), server_default="1", nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["reviewer_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id")
    )
    op.create_index("ix_reviewer_memory_id", "reviewer_memory", ["id"], unique=False)
    op.create_index("ix_reviewer_memory_reviewer_id", "reviewer_memory", ["reviewer_id"], unique=False)


def downgrade() -> None:
    op.drop_table("reviewer_memory")
    op.drop_table("reviewer_actions")
    op.drop_table("review_comments")
    op.drop_table("domain_criteria")
    op.drop_table("domain_frameworks")
    op.drop_table("reviewer_knowledge_base_chunks")
    op.drop_table("reviewer_knowledge_base")
    op.drop_table("manuscript_sections")
