"""domain events and outbox

Revision ID: a1d7c3e95b40
Revises: e8a3d1c7f025
Create Date: 2026-11-11 10:00:00.000000

SPEC-events R1, R4, R5:

- domain_events: append-only event log. seq is an identity column (order of
  writing). journal_id, manuscript_id and actor_id are plain uuids with no
  foreign keys, so events survive the rows they point to. A trigger refuses
  UPDATE and DELETE.
- event_outbox: one row per (event, handler) for delivery after commit.

Downgrade drops the trigger and its function before the tables, then the
enum types.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a1d7c3e95b40"
down_revision: Union[str, Sequence[str], None] = "e8a3d1c7f025"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ACTOR_TYPE = ("USER", "SYSTEM", "AGENT")
OUTBOX_STATUS = ("PENDING", "DELIVERED", "FAILED")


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


def upgrade() -> None:
    bind = op.get_bind()
    postgresql.ENUM(*ACTOR_TYPE, name="event_actor_type_enum").create(
        bind, checkfirst=True
    )
    postgresql.ENUM(*OUTBOX_STATUS, name="event_outbox_status_enum").create(
        bind, checkfirst=True
    )

    op.create_table(
        "domain_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("seq", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("type", sa.String(128), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("journal_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("manuscript_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "actor_type",
            postgresql.ENUM(*ACTOR_TYPE, name="event_actor_type_enum", create_type=False),
            nullable=False,
        ),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "payload",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        *_timestamps(),
        sa.UniqueConstraint("seq", name="uq_domain_events_seq"),
        sa.CheckConstraint(
            "(actor_type = 'SYSTEM') = (actor_id IS NULL)",
            name="ck_domain_events_actor",
        ),
    )
    op.create_index(
        "ix_domain_events_journal_seq",
        "domain_events",
        ["journal_id", sa.text("seq DESC")],
    )
    op.create_index(
        "ix_domain_events_manuscript_seq", "domain_events", ["manuscript_id", "seq"]
    )
    op.create_index("ix_domain_events_type", "domain_events", ["type"])

    op.execute(
        """
        CREATE OR REPLACE FUNCTION domain_events_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'domain_events is append-only (% refused)', TG_OP;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER domain_events_append_only"
        " BEFORE UPDATE OR DELETE ON domain_events"
        " FOR EACH ROW EXECUTE FUNCTION domain_events_append_only()"
    )

    op.create_table(
        "event_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "event_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("domain_events.id"),
            nullable=False,
        ),
        sa.Column("handler", sa.String(200), nullable=False),
        sa.Column(
            "status",
            postgresql.ENUM(
                *OUTBOX_STATUS, name="event_outbox_status_enum", create_type=False
            ),
            server_default="PENDING",
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("last_error", sa.String(500), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("event_id", "handler", name="uq_event_outbox_event_handler"),
    )
    op.create_index(
        "ix_event_outbox_status_next", "event_outbox", ["status", "next_attempt_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_event_outbox_status_next", table_name="event_outbox")
    op.drop_table("event_outbox")
    op.execute("DROP TRIGGER IF EXISTS domain_events_append_only ON domain_events")
    op.execute("DROP FUNCTION IF EXISTS domain_events_append_only()")
    op.drop_index("ix_domain_events_type", table_name="domain_events")
    op.drop_index("ix_domain_events_manuscript_seq", table_name="domain_events")
    op.drop_index("ix_domain_events_journal_seq", table_name="domain_events")
    op.drop_table("domain_events")
    op.execute("DROP TYPE IF EXISTS event_outbox_status_enum")
    op.execute("DROP TYPE IF EXISTS event_actor_type_enum")
