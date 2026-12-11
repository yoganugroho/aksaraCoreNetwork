"""
domain_events and event_outbox (SPEC-events R1, R4, R5), on a database built
by Alembic, so the migration itself is tested. Shares acnetwork_migtest with
test_membership_migration.
"""

import uuid

import psycopg2
import pytest
from sqlalchemy import create_engine

from alembic import command
from app.models import Base, DomainEvent, EventOutbox

from . import test_notifications_migration as notif_migration
from .conftest import _PG_HOST, _PG_PASS, _PG_PORT, _PG_USER, _TEST_DB_NAME
from .test_notifications_migration import _exists

cfg_cur = notif_migration.cfg_cur  # fresh DB migrated to head

BEFORE = "e8a3d1c7f025"  # head before the events migration


def _event(cur, journal_id=None, actor_type="SYSTEM", actor_id=None):
    eid = uuid.uuid4()
    cur.execute(
        "INSERT INTO domain_events (id, type, journal_id, actor_type, actor_id)"
        " VALUES (%s, 'test.thing.happened', %s, %s, %s) RETURNING seq",
        (
            str(eid),
            journal_id and str(journal_id),
            actor_type,
            actor_id and str(actor_id),
        ),
    )
    return eid, cur.fetchone()[0]


def test_seq_increases_with_each_insert(cfg_cur):
    _, cur = cfg_cur
    seqs = [_event(cur)[1] for _ in range(3)]
    assert seqs == sorted(seqs) and len(set(seqs)) == 3


def test_payload_defaults_to_empty_object(cfg_cur):
    _, cur = cfg_cur
    eid, _ = _event(cur)
    cur.execute(
        "SELECT payload, occurred_at FROM domain_events WHERE id = %s", (str(eid),)
    )
    payload, occurred_at = cur.fetchone()
    assert payload == {} and occurred_at is not None


def test_update_and_delete_are_refused(cfg_cur):
    """Criterion 2: refused at the database, for the owning user too."""
    _, cur = cfg_cur
    eid, _ = _event(cur)
    with pytest.raises(psycopg2.errors.RaiseException, match="append-only"):
        cur.execute(
            "UPDATE domain_events SET type = 'x.y.z' WHERE id = %s", (str(eid),)
        )
    with pytest.raises(psycopg2.errors.RaiseException, match="append-only"):
        cur.execute("DELETE FROM domain_events WHERE id = %s", (str(eid),))
    cur.execute("SELECT count(*) FROM domain_events")
    assert cur.fetchone() == (1,)


def test_truncate_still_works_for_test_cleanup(cfg_cur):
    _, cur = cfg_cur
    _event(cur)
    cur.execute("TRUNCATE domain_events CASCADE")
    cur.execute("SELECT count(*) FROM domain_events")
    assert cur.fetchone() == (0,)


def test_actor_id_required_unless_system(cfg_cur):
    _, cur = cfg_cur
    _event(cur, actor_type="USER", actor_id=uuid.uuid4())
    with pytest.raises(psycopg2.errors.CheckViolation):
        _event(cur, actor_type="USER")
    with pytest.raises(psycopg2.errors.CheckViolation):
        _event(cur, actor_type="SYSTEM", actor_id=uuid.uuid4())
    with pytest.raises(psycopg2.errors.InvalidTextRepresentation):
        _event(cur, actor_type="ROBOT", actor_id=uuid.uuid4())


def test_journal_id_has_no_foreign_key(cfg_cur):
    """Events point at ids that may not (or no longer) exist."""
    _, cur = cfg_cur
    _event(cur, journal_id=uuid.uuid4())


def test_indexes_exist(cfg_cur):
    _, cur = cfg_cur
    cur.execute(
        "SELECT indexname, indexdef FROM pg_indexes"
        " WHERE tablename IN ('domain_events', 'event_outbox')"
    )
    defs = dict(cur.fetchall())
    assert "(journal_id, seq DESC)" in defs["ix_domain_events_journal_seq"]
    assert "(manuscript_id, seq)" in defs["ix_domain_events_manuscript_seq"]
    assert "(type)" in defs["ix_domain_events_type"]
    assert "(status, next_attempt_at)" in defs["ix_event_outbox_status_next"]


def test_outbox_defaults_and_uniqueness(cfg_cur):
    _, cur = cfg_cur
    eid, _ = _event(cur)
    insert = "INSERT INTO event_outbox (id, event_id, handler) VALUES (%s, %s, 'h')"
    cur.execute(insert, (str(uuid.uuid4()), str(eid)))
    cur.execute("SELECT status, attempts, next_attempt_at FROM event_outbox")
    status, attempts, next_attempt_at = cur.fetchone()
    assert (status, attempts) == ("PENDING", 0) and next_attempt_at is not None

    with pytest.raises(psycopg2.errors.UniqueViolation):
        cur.execute(insert, (str(uuid.uuid4()), str(eid)))
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        cur.execute(insert, (str(uuid.uuid4()), str(uuid.uuid4())))


def test_downgrade_drops_tables_trigger_and_enums(cfg_cur):
    cfg, cur = cfg_cur
    command.downgrade(cfg, BEFORE)
    for table in ("domain_events", "event_outbox"):
        assert not _exists(cur, "table", table)
    for enum in ("event_actor_type_enum", "event_outbox_status_enum"):
        assert not _exists(cur, "type", enum)
    cur.execute("SELECT 1 FROM pg_proc WHERE proname = 'domain_events_append_only'")
    assert cur.fetchone() is None
    # And back up again cleanly.
    command.upgrade(cfg, "head")
    assert _exists(cur, "table", "domain_events")


def test_create_all_databases_get_the_trigger(create_test_db):
    """create_all-built test databases must refuse updates like migrated ones."""
    engine = create_engine(
        f"postgresql+psycopg2://{_PG_USER}:{_PG_PASS}@{_PG_HOST}:{_PG_PORT}/{_TEST_DB_NAME}"
    )
    tables = [DomainEvent.__table__, EventOutbox.__table__]
    Base.metadata.drop_all(engine, tables=tables)
    Base.metadata.create_all(engine, tables=tables)
    try:
        with engine.connect() as conn:
            raw = conn.connection.dbapi_connection
            raw.autocommit = True
            cur = raw.cursor()
            eid, _ = _event(cur)
            with pytest.raises(psycopg2.errors.RaiseException):
                cur.execute("DELETE FROM domain_events WHERE id = %s", (str(eid),))
    finally:
        Base.metadata.drop_all(engine, tables=tables)
        engine.dispose()
