"""sheet import

Revision ID: f7b2c9e4a1d3
Revises: cd1ae84f5a68
Create Date: 2026-11-20 13:00:00.000000

Past issues imported from a CSV or XLSX sheet: articles get the
SHEET_IMPORT source.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "f7b2c9e4a1d3"
down_revision: str | Sequence[str] | None = "cd1ae84f5a68"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_articles_source", "articles", type_="check")
    op.create_check_constraint(
        "ck_articles_source",
        "articles",
        "source IN ('EDITORIAL', 'MANUAL', 'OJS_IMPORT', 'SHEET_IMPORT')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_articles_source", "articles", type_="check")
    op.create_check_constraint(
        "ck_articles_source",
        "articles",
        "source IN ('EDITORIAL', 'MANUAL', 'OJS_IMPORT')",
    )
