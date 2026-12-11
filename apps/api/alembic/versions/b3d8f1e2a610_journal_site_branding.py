"""journal public site: branding presets, images, editorial board

Revision ID: b3d8f1e2a610
Revises: a6c3e9d27b14
Create Date: 2026-11-16 12:00:00.000000

SPEC-journal-setup R8 (branding presets) and R9 (editorial board; `orcid_ref` is display text, not an account link: SPEC-identity R4). Existing
journals get the classic template, the default font pair and no accent, so
their public page looks as before.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision: str = "b3d8f1e2a610"
down_revision: str | Sequence[str] | None = "a6c3e9d27b14"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "journals",
        sa.Column(
            "site_template", sa.String(20), nullable=False, server_default="CLASSIC"
        ),
    )
    op.add_column(
        "journals",
        sa.Column(
            "site_font",
            sa.String(30),
            nullable=False,
            server_default="NEWSREADER_INTER",
        ),
    )
    op.add_column("journals", sa.Column("site_accent", sa.String(7), nullable=True))
    op.create_check_constraint(
        "ck_journals_site_template",
        "journals",
        "site_template IN ('CLASSIC', 'COVER', 'MINIMAL')",
    )
    op.create_check_constraint(
        "ck_journals_site_font",
        "journals",
        "site_font IN ('NEWSREADER_INTER', 'SOURCE_SERIF_SANS', 'CRIMSON_ATKINSON', 'PLEX_SERIF_SANS')",
    )
    op.create_check_constraint(
        "ck_journals_site_accent", "journals", "site_accent ~ '^#[0-9a-f]{6}$'"
    )

    op.create_table(
        "journal_assets",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "journal_id",
            UUID(as_uuid=True),
            sa.ForeignKey("journals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("storage_key", sa.String(255), nullable=False),
        sa.Column("media_type", sa.String(50), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column(
            "created_by",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "kind IN ('LOGO', 'COVER', 'BOARD_PHOTO')", name="ck_journal_assets_kind"
        ),
    )
    op.create_index("ix_journal_assets_journal_id", "journal_assets", ["journal_id"])
    op.create_index(
        "uq_journal_assets_single_kind",
        "journal_assets",
        ["journal_id", "kind"],
        unique=True,
        postgresql_where=sa.text("kind IN ('LOGO', 'COVER')"),
    )

    op.create_table(
        "journal_board_members",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "journal_id",
            UUID(as_uuid=True),
            sa.ForeignKey("journals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("title", sa.String(120), nullable=True),
        sa.Column("affiliation", sa.String(255), nullable=True),
        sa.Column("orcid_ref", sa.String(19), nullable=True),
        sa.Column(
            "photo_asset_id",
            UUID(as_uuid=True),
            sa.ForeignKey("journal_assets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_journal_board_members_journal_id", "journal_board_members", ["journal_id"]
    )


def downgrade() -> None:
    op.drop_table("journal_board_members")
    op.drop_table("journal_assets")
    op.drop_constraint("ck_journals_site_accent", "journals", type_="check")
    op.drop_constraint("ck_journals_site_font", "journals", type_="check")
    op.drop_constraint("ck_journals_site_template", "journals", type_="check")
    op.drop_column("journals", "site_accent")
    op.drop_column("journals", "site_font")
    op.drop_column("journals", "site_template")
