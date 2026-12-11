"""production

Revision ID: d8f3a1c6e270
Revises: c5b8e2f4a913
Create Date: 2026-11-18 14:00:00.000000

Task T2 of tasks/production (SPEC-production R2, R4): copyedit_rounds and
proofs; and copyedit_skips (R1, the editor's note when skipping copyedit,
added in T3 before this migration was released). reminded_at on rounds and
proofs (R5's one reminder) was added in T5, also before release; the
triggers don't count it as content. One open round and one unfinished proof per manuscript (partial
unique indexes). An answered round and a finished proof never change: a
trigger refuses any change to their content, while still letting ON DELETE
SET NULL clear a deleted user and letting a manuscript's rows cascade.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "d8f3a1c6e270"
down_revision: str | Sequence[str] | None = "c5b8e2f4a913"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)

# Kept in step with app/models/production.py, which attaches the same
# functions and triggers to create_all-built test databases.
ROUND_CONTENT = (
    "manuscript_id",
    "version_id",
    "number",
    "status",
    "editor_file_id",
    "editor_note",
    "sent_at",
    "answered_at",
    "answer_note",
    "author_file_id",
)
PROOF_CONTENT = (
    "manuscript_id",
    "galley_file_id",
    "status",
    "requested_at",
    "author_answered_at",
    "author_note",
    "author_file_id",
    "signed_off_at",
    "override_reason",
)


def _changed(columns: Sequence[str]) -> str:
    old = ", ".join(f"OLD.{c}" for c in columns)
    new = ", ".join(f"NEW.{c}" for c in columns)
    return f"({old}) IS DISTINCT FROM ({new})"


TRIGGERS = {
    "copyedit_rounds": (
        "copyedit_rounds_answered_is_final",
        "copyedit_rounds: an answered round is never changed",
        f"OLD.status <> 'OPEN' AND {_changed(ROUND_CONTENT)}",
    ),
    "proofs": (
        "proofs_finished_is_final",
        "proofs: a finished proof is never changed",
        "OLD.status IN ('CORRECTIONS_SENT', 'SIGNED_OFF')"
        f" AND {_changed(PROOF_CONTENT)}",
    ),
}


def _filled(column: str) -> str:
    return f"({column} IS NOT NULL AND btrim({column}) <> '')"


def _user(name: str) -> sa.Column:
    return sa.Column(
        name, UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


def _file(name: str, nullable: bool) -> sa.Column:
    return sa.Column(name, UUID, sa.ForeignKey("files.id"), nullable=nullable)


def _manuscript() -> sa.Column:
    return sa.Column(
        "manuscript_id",
        UUID,
        sa.ForeignKey("manuscripts.id", ondelete="CASCADE"),
        nullable=False,
    )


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
        "copyedit_rounds",
        sa.Column("id", UUID, primary_key=True),
        _manuscript(),
        sa.Column(
            "version_id",
            UUID,
            sa.ForeignKey("manuscript_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), server_default="OPEN", nullable=False),
        _file("editor_file_id", nullable=False),
        sa.Column("editor_note", sa.Text(), nullable=False),
        _user("sent_by"),
        sa.Column(
            "sent_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        _user("answered_by"),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("answer_note", sa.Text(), nullable=True),
        _file("author_file_id", nullable=True),
        sa.Column("reminded_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('OPEN', 'APPROVED', 'CHANGES_REQUESTED')",
            name="ck_copyedit_rounds_status",
        ),
        sa.CheckConstraint("number > 0", name="ck_copyedit_rounds_number"),
        sa.CheckConstraint(
            "(status = 'OPEN') = (answered_at IS NULL)",
            name="ck_copyedit_rounds_answered",
        ),
        sa.CheckConstraint(
            f"status <> 'CHANGES_REQUESTED' OR {_filled('answer_note')}",
            name="ck_copyedit_rounds_changes_need_a_note",
        ),
        sa.CheckConstraint(
            "author_file_id IS NULL OR status = 'CHANGES_REQUESTED'",
            name="ck_copyedit_rounds_author_file",
        ),
        sa.UniqueConstraint(
            "manuscript_id", "number", name="uq_copyedit_rounds_manuscript_number"
        ),
    )
    op.create_index(
        "ix_copyedit_rounds_manuscript_id", "copyedit_rounds", ["manuscript_id"]
    )
    op.create_index(
        "uq_copyedit_rounds_one_open",
        "copyedit_rounds",
        ["manuscript_id"],
        unique=True,
        postgresql_where=sa.text("status = 'OPEN'"),
    )

    op.create_table(
        "copyedit_skips",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "manuscript_id",
            UUID,
            sa.ForeignKey("manuscripts.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("note", sa.Text(), nullable=False),
        _user("skipped_by"),
        sa.Column(
            "skipped_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        *_timestamps(),
        sa.CheckConstraint(_filled("note"), name="ck_copyedit_skips_note"),
    )

    op.create_table(
        "proofs",
        sa.Column("id", UUID, primary_key=True),
        _manuscript(),
        _file("galley_file_id", nullable=False),
        sa.Column("status", sa.String(20), server_default="REQUESTED", nullable=False),
        _user("requested_by"),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        _user("author_answered_by"),
        sa.Column("author_answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("author_note", sa.Text(), nullable=True),
        _file("author_file_id", nullable=True),
        _user("signed_off_by"),
        sa.Column("signed_off_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("override_reason", sa.Text(), nullable=True),
        sa.Column("reminded_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('REQUESTED', 'AUTHOR_APPROVED', 'CORRECTIONS_SENT',"
            " 'SIGNED_OFF')",
            name="ck_proofs_status",
        ),
        sa.CheckConstraint(
            "status <> 'REQUESTED' OR author_answered_at IS NULL",
            name="ck_proofs_requested_has_no_answer",
        ),
        sa.CheckConstraint(
            "status NOT IN ('AUTHOR_APPROVED', 'CORRECTIONS_SENT')"
            " OR author_answered_at IS NOT NULL",
            name="ck_proofs_answer_has_a_time",
        ),
        sa.CheckConstraint(
            f"status <> 'CORRECTIONS_SENT' OR {_filled('author_note')}",
            name="ck_proofs_corrections_need_a_note",
        ),
        sa.CheckConstraint(
            "author_file_id IS NULL OR status = 'CORRECTIONS_SENT'",
            name="ck_proofs_author_file",
        ),
        sa.CheckConstraint(
            "(status = 'SIGNED_OFF') = (signed_off_at IS NOT NULL)",
            name="ck_proofs_signed_off",
        ),
        sa.CheckConstraint(
            "status <> 'SIGNED_OFF' OR author_answered_at IS NOT NULL"
            f" OR {_filled('override_reason')}",
            name="ck_proofs_override_needs_a_reason",
        ),
        sa.CheckConstraint(
            "override_reason IS NULL"
            " OR (status = 'SIGNED_OFF' AND author_answered_at IS NULL)",
            name="ck_proofs_override_only_without_answer",
        ),
    )
    op.create_index("ix_proofs_manuscript_id", "proofs", ["manuscript_id"])
    op.create_index(
        "uq_proofs_one_unfinished",
        "proofs",
        ["manuscript_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('REQUESTED', 'AUTHOR_APPROVED')"),
    )

    for table, (function, message, when) in TRIGGERS.items():
        op.execute(
            f"""
CREATE OR REPLACE FUNCTION {function}() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '{message}';
END;
$$ LANGUAGE plpgsql
"""
        )
        op.execute(
            f"CREATE TRIGGER {function} BEFORE UPDATE ON {table}"
            f" FOR EACH ROW WHEN ({when}) EXECUTE FUNCTION {function}()"
        )


def downgrade() -> None:
    for table, (function, _message, _when) in TRIGGERS.items():
        op.execute(f"DROP TRIGGER IF EXISTS {function} ON {table}")
    op.drop_table("proofs")
    op.drop_table("copyedit_skips")
    op.drop_table("copyedit_rounds")
    for function, _message, _when in TRIGGERS.values():
        op.execute(f"DROP FUNCTION IF EXISTS {function}()")
