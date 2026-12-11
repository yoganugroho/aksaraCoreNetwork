"""files, manuscript versions and manuscripts.journal_id

Revision ID: b3e6f0a17c52
Revises: a1d7c3e95b40
Create Date: 2026-11-11 16:00:00.000000

SPEC-files R1, R6 (expand step):

- manuscripts.journal_id: nullable, NULL for every existing row. Only
  `submissions` (M1-8) will set it.
- manuscript_versions: the minimal table (manuscript, number, submitted_at);
  `submissions` extends it.
- files: one row per stored file, with stage, component and the
  anonymization columns for review copies.
- Backfill: every existing manuscript gets version 1 and one SUBMISSION file
  built from file_path, original_filename and file_size_bytes. Only the
  columns are read; stored objects aren't touched or moved. Phase 0 accepted
  PDFs only, hence the media type. The Phase 0 columns stay.

Downgrade drops the new tables, column and enum types; the Phase 0 columns
were never changed, so nothing is lost that the upgrade can't rebuild.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b3e6f0a17c52"
down_revision: Union[str, Sequence[str], None] = "a1d7c3e95b40"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STAGE = (
    "SUBMISSION",
    "SUPPLEMENT",
    "REVIEW_COPY",
    "REVIEW_ATTACHMENT",
    "DECISION_ATTACHMENT",
)
COMPONENT = ("MANUSCRIPT", "BLINDED_MANUSCRIPT", "TITLE_PAGE")
ANON_STATUS = ("NOT_REQUIRED", "PENDING", "CLEAN", "HITS", "NOT_SCANNED", "FAILED")


def _uuid() -> postgresql.UUID:
    return postgresql.UUID(as_uuid=True)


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


def _enum(values: tuple[str, ...], name: str) -> postgresql.ENUM:
    return postgresql.ENUM(*values, name=name, create_type=False)


def upgrade() -> None:
    bind = op.get_bind()
    for values, name in (
        (STAGE, "file_stage_enum"),
        (COMPONENT, "file_component_enum"),
        (ANON_STATUS, "file_anon_status_enum"),
    ):
        postgresql.ENUM(*values, name=name).create(bind, checkfirst=True)

    op.add_column("manuscripts", sa.Column("journal_id", _uuid(), nullable=True))
    op.create_foreign_key(
        "fk_manuscripts_journal_id", "manuscripts", "journals", ["journal_id"], ["id"]
    )
    op.create_index("ix_manuscripts_journal_id", "manuscripts", ["journal_id"])

    op.create_table(
        "manuscript_versions",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "manuscript_id",
            _uuid(),
            sa.ForeignKey("manuscripts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "manuscript_id", "number", name="uq_manuscript_versions_manuscript_number"
        ),
        sa.CheckConstraint("number >= 1", name="ck_manuscript_versions_number_positive"),
    )

    op.create_table(
        "files",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "manuscript_id",
            _uuid(),
            sa.ForeignKey("manuscripts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "version_id",
            _uuid(),
            sa.ForeignKey("manuscript_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stage", _enum(STAGE, "file_stage_enum"), nullable=False),
        sa.Column("component", _enum(COMPONENT, "file_component_enum"), nullable=True),
        sa.Column("storage_key", sa.String(1000), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("media_type", sa.String(255), nullable=True),
        sa.Column(
            "uploaded_by",
            _uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("derived_from_id", _uuid(), sa.ForeignKey("files.id"), nullable=True),
        sa.Column("frozen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "anon_status", _enum(ANON_STATUS, "file_anon_status_enum"), nullable=True
        ),
        sa.Column("anon_report", postgresql.JSONB(), nullable=True),
        sa.Column(
            "confirmed_by",
            _uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "component IS NULL OR stage = 'SUBMISSION'",
            name="ck_files_component_only_on_submission",
        ),
    )
    op.create_index("ix_files_manuscript_id", "files", ["manuscript_id"])
    op.create_index("ix_files_version_id", "files", ["version_id"])

    # Backfill: version 1 and one SUBMISSION file per existing manuscript.
    op.execute(
        """
        INSERT INTO manuscript_versions (id, manuscript_id, number, created_at, updated_at)
        SELECT gen_random_uuid(), id, 1, created_at, created_at FROM manuscripts
        """
    )
    op.execute(
        """
        INSERT INTO files (
            id, manuscript_id, version_id, stage, component, storage_key,
            original_filename, size_bytes, media_type, uploaded_by,
            created_at, updated_at
        )
        SELECT gen_random_uuid(), m.id, v.id, 'SUBMISSION', 'MANUSCRIPT', m.file_path,
               m.original_filename, m.file_size_bytes, 'application/pdf', m.owner_id,
               m.created_at, m.created_at
        FROM manuscripts m
        JOIN manuscript_versions v ON v.manuscript_id = m.id AND v.number = 1
        """
    )

    if context.is_offline_mode():
        return  # --sql output: nothing to count
    manuscripts, versions, files = (
        bind.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one()
        for table in ("manuscripts", "manuscript_versions", "files")
    )
    print(f"files backfill: {manuscripts} manuscripts: {versions} versions, {files} files")
    if not manuscripts == versions == files:
        raise RuntimeError("files backfill: the counts don't match; nothing was committed")


def downgrade() -> None:
    op.drop_index("ix_files_version_id", table_name="files")
    op.drop_index("ix_files_manuscript_id", table_name="files")
    op.drop_table("files")
    op.drop_table("manuscript_versions")
    op.drop_index("ix_manuscripts_journal_id", table_name="manuscripts")
    op.drop_constraint("fk_manuscripts_journal_id", "manuscripts", type_="foreignkey")
    op.drop_column("manuscripts", "journal_id")
    for name in ("file_anon_status_enum", "file_component_enum", "file_stage_enum"):
        op.execute(f"DROP TYPE IF EXISTS {name}")
