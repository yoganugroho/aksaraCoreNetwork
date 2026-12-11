"""journal settings: profile, languages and license, review settings, AI policy

Revision ID: c9d4e2f81a37
Revises: b3e6f0a17c52
Create Date: 2026-11-12 10:00:00.000000

SPEC-journal-setup R1–R5, R7 (task J1): the settings are columns on
`journals`, with the spec's defaults. Validation of formats and lists
(ISSN, languages, licenses, assistants) lives in the app (J2); the database
holds the short-name pattern and uniqueness, the blind modes and the ranges.

Backfill: every existing journal gets a short name made from its name
(ASCII-folded, lowercase, hyphens, at most 20 characters), made unique with
"-2", "-3", ...; a name that yields fewer than two characters (a non-Latin
script, say) gets "journal-<n>". Every journal stays closed for submissions.

A journal inserted without a short name afterwards gets a placeholder,
"journal-" and 8 random hex digits, which the manager can change until the
first submission (spec decision 3).

Downgrade drops the new columns; nothing else was changed.
"""
import re
import unicodedata
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c9d4e2f81a37"
down_revision: Union[str, Sequence[str], None] = "b3e6f0a17c52"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHORT_NAME_MAX = 20
PLACEHOLDER = "'journal-' || substr(md5(random()::text), 1, 8)"


def _list() -> sa.Column:
    return postgresql.JSONB()


COLUMNS: list[sa.Column] = [
    sa.Column("description", sa.Text(), nullable=True),
    sa.Column("publisher", sa.String(255), nullable=True),
    sa.Column("issn_print", sa.String(9), nullable=True),
    sa.Column("issn_online", sa.String(9), nullable=True),
    sa.Column("contact_email", sa.String(255), nullable=True),
    sa.Column("author_guidelines", sa.Text(), nullable=True),
    sa.Column("primary_language", sa.String(35), nullable=True),
    sa.Column(
        "other_languages", _list(), nullable=False, server_default=sa.text("'[]'::jsonb")
    ),
    sa.Column("default_license", sa.String(50), nullable=True),
    sa.Column(
        "blind_mode", sa.String(20), nullable=False, server_default="DOUBLE_BLIND"
    ),
    sa.Column("reviewers_per_paper", sa.Integer(), nullable=False, server_default="2"),
    sa.Column("review_days", sa.Integer(), nullable=False, server_default="21"),
    sa.Column(
        "allow_suggested_reviewers", sa.Boolean(), nullable=False, server_default="false"
    ),
    sa.Column(
        "require_coauthor_confirmation",
        sa.Boolean(),
        nullable=False,
        server_default="false",
    ),
    sa.Column(
        "open_for_submissions", sa.Boolean(), nullable=False, server_default="false"
    ),
    sa.Column("ai_enabled", sa.Boolean(), nullable=False, server_default="false"),
    sa.Column(
        "allowed_assistants",
        _list(),
        nullable=False,
        server_default=sa.text("'[]'::jsonb"),
    ),
    sa.Column(
        "allowed_providers", _list(), nullable=False, server_default=sa.text("'[]'::jsonb")
    ),
    sa.Column("ai_local_only", sa.Boolean(), nullable=False, server_default="false"),
    sa.Column(
        "author_disclosure_required", sa.Boolean(), nullable=False, server_default="true"
    ),
    sa.Column(
        "author_consent_required", sa.Boolean(), nullable=False, server_default="false"
    ),
]

CHECKS = {
    "ck_journals_short_name_format": "short_name ~ '^[a-z0-9-]{2,20}$'",
    "ck_journals_blind_mode": "blind_mode IN ('SINGLE_BLIND', 'DOUBLE_BLIND')",
    "ck_journals_reviewers_per_paper_range": "reviewers_per_paper BETWEEN 1 AND 5",
    "ck_journals_review_days_range": "review_days BETWEEN 7 AND 90",
}


def _slug(name: str) -> str | None:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")
    slug = slug[:SHORT_NAME_MAX].rstrip("-")
    return slug if len(slug) >= 2 else None


def _unique(base: str, taken: set[str]) -> str:
    if base not in taken:
        return base
    n = 2
    while True:
        suffix = f"-{n}"
        candidate = base[: SHORT_NAME_MAX - len(suffix)].rstrip("-") + suffix
        if candidate not in taken:
            return candidate
        n += 1


def _fallback(taken: set[str]) -> str:
    n = 1
    while f"journal-{n}" in taken:
        n += 1
    return f"journal-{n}"


def upgrade() -> None:
    op.add_column("journals", sa.Column("short_name", sa.String(20), nullable=True))
    for column in COLUMNS:
        op.add_column("journals", column)

    if not context.is_offline_mode():
        bind = op.get_bind()
        rows = bind.execute(
            sa.text("SELECT id, name FROM journals ORDER BY created_at, id")
        ).all()
        taken: set[str] = set()
        for journal_id, name in rows:
            slug = _slug(name)
            short = _unique(slug, taken) if slug else _fallback(taken)
            taken.add(short)
            bind.execute(
                sa.text("UPDATE journals SET short_name = :s WHERE id = :id"),
                {"s": short, "id": journal_id},
            )

    op.alter_column(
        "journals",
        "short_name",
        nullable=False,
        server_default=sa.text(PLACEHOLDER),
    )
    op.create_unique_constraint("uq_journals_short_name", "journals", ["short_name"])
    for name, condition in CHECKS.items():
        op.create_check_constraint(name, "journals", condition)


def downgrade() -> None:
    for name in CHECKS:
        op.drop_constraint(name, "journals", type_="check")
    op.drop_constraint("uq_journals_short_name", "journals", type_="unique")
    for column in reversed(COLUMNS):
        op.drop_column("journals", column.name)
    op.drop_column("journals", "short_name")
