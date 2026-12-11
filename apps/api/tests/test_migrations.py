"""
Model/migration drift check — no database required.

Renders `alembic upgrade head` as offline SQL and asserts that every
table and column declared on the ORM models is created by some
migration. Catches model changes that ship without a migration (which
break every query on Alembic-built databases while create_all-based
tests stay green).
"""
import io
import re
from pathlib import Path

from alembic import command
from alembic.config import Config
from app.models import Base

API_ROOT = Path(__file__).resolve().parents[1]

_ADD = re.compile(r"ALTER TABLE (\w+) ADD COLUMN (?:IF NOT EXISTS )?(\w+)")
_DROP = re.compile(r"ALTER TABLE (\w+) DROP COLUMN (?:IF EXISTS )?(\w+)")
_RENAME = re.compile(r"ALTER TABLE (\w+) RENAME COLUMN (\w+) TO (\w+)")
_CREATE = re.compile(r"CREATE TABLE (\w+) \((.*?)\n\);", re.S)
_CREATE_COL = re.compile(r"^\s+(\w+) ", re.M)


def _migrated_columns() -> dict[str, set[str]]:
    buf = io.StringIO()
    cfg = Config(str(API_ROOT / "alembic.ini"), output_buffer=buf)
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    command.upgrade(cfg, "head", sql=True)
    sql = buf.getvalue()

    # Statements are emitted in migration order, so apply them in order.
    events = []
    for m in _CREATE.finditer(sql):
        events.append((m.start(), "create", m.group(1), set(_CREATE_COL.findall(m.group(2)))))
    for m in _ADD.finditer(sql):
        events.append((m.start(), "add", m.group(1), m.group(2)))
    for m in _DROP.finditer(sql):
        events.append((m.start(), "drop", m.group(1), m.group(2)))
    for m in _RENAME.finditer(sql):
        events.append((m.start(), "rename", m.group(1), (m.group(2), m.group(3))))

    tables: dict[str, set[str]] = {}
    for _, kind, table, arg in sorted(events, key=lambda e: e[0]):
        cols = tables.setdefault(table, set())
        if kind == "create":
            cols.update(arg)
        elif kind == "add":
            cols.add(arg)
        elif kind == "drop":
            cols.discard(arg)
        else:
            cols.discard(arg[0])
            cols.add(arg[1])
    return tables


def test_every_model_column_has_a_migration():
    migrated = _migrated_columns()
    problems = []
    for table in Base.metadata.sorted_tables:
        if table.name not in migrated:
            problems.append(f"table {table.name} is never created")
            continue
        missing = {c.name for c in table.columns} - migrated[table.name]
        if missing:
            problems.append(f"{table.name}: {sorted(missing)}")
    assert not problems, "Model columns without a migration:\n" + "\n".join(problems)
