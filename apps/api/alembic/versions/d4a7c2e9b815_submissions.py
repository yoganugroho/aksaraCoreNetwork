"""submissions

Revision ID: d4a7c2e9b815
Revises: c7e2a9d4f318
Create Date: 2026-11-16 18:00:00.000000

SPEC-submissions, task S1: the submission record.

- manuscripts: number, editorial_state, reference_list, cover_letter,
  declarations, response_to_reviewers, ai_consent_at/_by, license_id.
  Journal manuscripts that exist already become SUBMITTED (spec R10), so the
  CHECK "a journal manuscript has a state, a personal one doesn't" holds.
- manuscript_versions.snapshot.
- manuscript_texts, contributors, contributor_affiliations,
  reviewer_suggestions, submission_counters.
- file_component_enum gets RESPONSE_TO_REVIEWERS (SPEC-decisions R5).
  Postgres can't drop an enum value, so the downgrade leaves it; it is unused
  without this migration's code.

The Phase 0 backfill of contributors and texts is S3, a migration of its own.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import context, op

revision: str = "d4a7c2e9b815"
down_revision: str | Sequence[str] | None = "c7e2a9d4f318"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATES = (
    "DRAFT",
    "SUBMITTED",
    "DESK_REVIEW",
    "DESK_REJECTED",
    "RETURNED_TO_AUTHOR",
    "UNDER_REVIEW",
    "AWAITING_DECISION",
    "ACCEPTED",
    "REJECTED",
    "REVISION_REQUESTED",
    "WITHDRAWN",
)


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


def _id() -> sa.Column:
    return sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True)


def _manuscript_fk() -> sa.Column:
    return sa.Column(
        "manuscript_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("manuscripts.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            "ALTER TYPE file_component_enum ADD VALUE IF NOT EXISTS 'RESPONSE_TO_REVIEWERS'"
        )

    # ── manuscripts ────────────────────────────────────────────────────────
    op.add_column("manuscripts", sa.Column("number", sa.Integer(), nullable=True))
    op.add_column(
        "manuscripts", sa.Column("editorial_state", sa.String(32), nullable=True)
    )
    op.add_column(
        "manuscripts", sa.Column("reference_list", postgresql.JSONB(), nullable=True)
    )
    op.add_column("manuscripts", sa.Column("cover_letter", sa.Text(), nullable=True))
    op.add_column(
        "manuscripts", sa.Column("declarations", postgresql.JSONB(), nullable=True)
    )
    op.add_column(
        "manuscripts", sa.Column("response_to_reviewers", sa.Text(), nullable=True)
    )
    op.add_column(
        "manuscripts",
        sa.Column("ai_consent_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "manuscripts",
        sa.Column(
            "ai_consent_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL", name="fk_manuscripts_ai_consent_by"
            ),
            nullable=True,
        ),
    )
    op.add_column("manuscripts", sa.Column("license_id", sa.String(50), nullable=True))

    op.execute(
        "UPDATE manuscripts SET editorial_state = 'SUBMITTED' WHERE journal_id IS NOT NULL"
    )
    if not context.is_offline_mode():
        count = (
            op.get_bind()
            .execute(
                sa.text("SELECT count(*) FROM manuscripts WHERE journal_id IS NOT NULL")
            )
            .scalar_one()
        )
        print(f"submissions: {count} journal manuscripts set to SUBMITTED")

    op.create_unique_constraint(
        "uq_manuscripts_journal_number", "manuscripts", ["journal_id", "number"]
    )
    op.create_check_constraint(
        "ck_manuscripts_editorial_state",
        "manuscripts",
        "editorial_state IN (" + ", ".join(f"'{s}'" for s in STATES) + ")",
    )
    op.create_check_constraint(
        "ck_manuscripts_state_iff_journal",
        "manuscripts",
        "(journal_id IS NULL) = (editorial_state IS NULL)",
    )
    op.create_check_constraint(
        "ck_manuscripts_number_positive", "manuscripts", "number >= 1"
    )

    op.add_column(
        "manuscript_versions", sa.Column("snapshot", postgresql.JSONB(), nullable=True)
    )

    # ── new tables ─────────────────────────────────────────────────────────
    op.create_table(
        "manuscript_texts",
        _id(),
        _manuscript_fk(),
        sa.Column("language", sa.String(35), nullable=False),
        sa.Column("title", sa.String(500), nullable=True),
        sa.Column("abstract", sa.Text(), nullable=True),
        sa.Column("keywords", postgresql.JSONB(), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "manuscript_id", "language", name="uq_manuscript_texts_language"
        ),
    )

    op.create_table(
        "contributors",
        _id(),
        _manuscript_fk(),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("given_name", sa.String(200), nullable=True),
        sa.Column("family_name", sa.String(200), nullable=True),
        sa.Column("display_name", sa.String(300), nullable=False),
        sa.Column("email", sa.String(320), nullable=True),
        sa.Column("orcid_id", sa.String(19), nullable=True),
        sa.Column(
            "orcid_verified", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column(
            "credit_roles", postgresql.JSONB(), server_default="[]", nullable=False
        ),
        sa.Column(
            "is_corresponding", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("confirmation", sa.String(10), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "manuscript_id", "position", name="uq_contributors_position"
        ),
        sa.CheckConstraint("position >= 1", name="ck_contributors_position_positive"),
        sa.CheckConstraint(
            "confirmation IN ('PENDING', 'CONFIRMED', 'DECLINED')",
            name="ck_contributors_confirmation",
        ),
    )
    op.create_index(
        "uq_contributors_one_corresponding",
        "contributors",
        ["manuscript_id"],
        unique=True,
        postgresql_where=sa.text("is_corresponding"),
    )

    op.create_table(
        "contributor_affiliations",
        _id(),
        sa.Column(
            "contributor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("contributors.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(500), nullable=False),
        sa.Column("ror_id", sa.String(9), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "contributor_id", "position", name="uq_contributor_affiliations_position"
        ),
        sa.CheckConstraint(
            "position >= 1", name="ck_contributor_affiliations_position_positive"
        ),
    )

    op.create_table(
        "reviewer_suggestions",
        _id(),
        _manuscript_fk(),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("email", sa.String(320), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "kind IN ('SUGGESTED', 'EXCLUDED')", name="ck_reviewer_suggestions_kind"
        ),
    )

    op.create_table(
        "submission_counters",
        sa.Column(
            "journal_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("journals.id"),
            primary_key=True,
        ),
        sa.Column("last_number", sa.Integer(), server_default="0", nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "last_number >= 0", name="ck_submission_counters_non_negative"
        ),
    )


def downgrade() -> None:
    op.drop_table("submission_counters")
    op.drop_table("reviewer_suggestions")
    op.drop_table("contributor_affiliations")
    op.drop_index("uq_contributors_one_corresponding", table_name="contributors")
    op.drop_table("contributors")
    op.drop_table("manuscript_texts")
    op.drop_column("manuscript_versions", "snapshot")

    op.drop_constraint("ck_manuscripts_number_positive", "manuscripts", type_="check")
    op.drop_constraint("ck_manuscripts_state_iff_journal", "manuscripts", type_="check")
    op.drop_constraint("ck_manuscripts_editorial_state", "manuscripts", type_="check")
    op.drop_constraint("uq_manuscripts_journal_number", "manuscripts", type_="unique")
    for column in (
        "license_id",
        "ai_consent_by",
        "ai_consent_at",
        "response_to_reviewers",
        "declarations",
        "cover_letter",
        "reference_list",
        "editorial_state",
        "number",
    ):
        op.drop_column("manuscripts", column)
