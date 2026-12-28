"""mail settings

Revision ID: d7a1f3c9b205
Revises: c6e2a8d4f051
Create Date: 2026-12-28 18:00:00.000000

The mail server a super admin can save under Settings. Empty until then: the
SMTP_* env values keep working.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d7a1f3c9b205"
down_revision: str | Sequence[str] | None = "c6e2a8d4f051"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mail_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("security", sa.String(8), nullable=False),
        sa.Column("username", sa.String(255), nullable=False),
        sa.Column("password_encrypted", sa.Text(), nullable=True),
        sa.Column("mail_from", sa.String(320), nullable=False),
        sa.Column("mail_from_name", sa.String(200), nullable=False),
        *(
            sa.Column(
                name,
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            )
            for name in ("created_at", "updated_at")
        ),
        sa.CheckConstraint("id = 1", name="ck_mail_settings_one_row"),
    )


def downgrade() -> None:
    op.drop_table("mail_settings")
