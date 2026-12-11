"""production states and stages

Revision ID: c5b8e2f4a913
Revises: a7d3e9c1b452
Create Date: 2026-11-18 12:00:00.000000

Task T1 of tasks/production (editorial-workflow and files M2 deltas):

- manuscripts.editorial_state may also be IN_COPYEDIT, IN_PRODUCTION,
  SCHEDULED and PUBLISHED (the CHECK is widened).
- file_stage_enum gets COPYEDIT and GALLEY. Postgres can't drop an enum
  value, so the downgrade leaves them; they are unused without this code.

The downgrade refuses while any manuscript is in one of the new states, since
the old CHECK would reject it.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import context, op

revision: str = "c5b8e2f4a913"
down_revision: str | Sequence[str] | None = "a7d3e9c1b452"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATES = (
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
NEW_STATES = ("IN_COPYEDIT", "IN_PRODUCTION", "SCHEDULED", "PUBLISHED")

CHECK = "ck_manuscripts_editorial_state"


def _in(states: Sequence[str]) -> str:
    return "editorial_state IN (" + ", ".join(f"'{s}'" for s in states) + ")"


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for stage in ("COPYEDIT", "GALLEY"):
            op.execute(f"ALTER TYPE file_stage_enum ADD VALUE IF NOT EXISTS '{stage}'")

    op.drop_constraint(CHECK, "manuscripts", type_="check")
    op.create_check_constraint(CHECK, "manuscripts", _in(OLD_STATES + NEW_STATES))


def downgrade() -> None:
    if not context.is_offline_mode():
        count = (
            op.get_bind()
            .execute(
                sa.text(
                    "SELECT count(*) FROM manuscripts WHERE editorial_state IN ("
                    + ", ".join(f"'{s}'" for s in NEW_STATES)
                    + ")"
                )
            )
            .scalar_one()
        )
        if count:
            raise RuntimeError(
                f"{count} manuscripts are in a production state; "
                "move them back to ACCEPTED before downgrading"
            )
    op.drop_constraint(CHECK, "manuscripts", type_="check")
    op.create_check_constraint(CHECK, "manuscripts", _in(OLD_STATES))
