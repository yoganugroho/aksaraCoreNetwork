"""
The OJS import command line (tasks/ojs-import OI8; plan decision 2):

    python -m app.cli.ojs_import --journal SHORT --file PATH --as EMAIL
    python -m app.cli.ojs_import --journal SHORT --confirm RUN_ID --as EMAIL

Real database (the CLI opens its own connection to the test database);
storage is faked.
"""

import json
import uuid

import pytest
from sqlalchemy import func, select

from app.cli import ojs_import as cli
from app.models import Article, ImportRun
from app.services.storage_service import StorageService
from tests.fixtures.ojs.build import write

from . import test_publishing_articles as _pb2

world, client, ready = _pb2.world, _pb2.client, _pb2.ready


@pytest.fixture
def storage(monkeypatch):
    objects: dict[str, bytes] = {}

    def upload(self, key, f, content_type):
        objects[key] = f.read()
        return key

    def open_object(self, key):
        data = objects[key]
        return iter([data[i : i + 65536] for i in range(0, len(data), 65536)]), len(
            data
        )

    monkeypatch.setattr(StorageService, "__init__", lambda self: None)
    monkeypatch.setattr(StorageService, "upload", upload)
    monkeypatch.setattr(StorageService, "open_object", open_object)
    return objects


def _out(capsys) -> dict:
    return json.loads(capsys.readouterr().out)


async def test_dry_run_then_confirm(ready, db_session, storage, tmp_path, capsys):
    w = ready
    path = write(tmp_path / "export.xml", "3.3")
    args = ["--journal", w.journal.short_name, "--as", w.manager.email]
    assert (
        await cli.run(
            [*args, "--file", str(path), "--ojs-base-url", "https://old.example.org/j"]
        )
        == 0
    )
    dry = _out(capsys)
    assert dry["status"] == "READY"
    assert dry["report"]["summary"]["articles"] == {"import": 50}
    run_id = dry["id"]

    assert await cli.run([*args, "--confirm", run_id]) == 0
    done = _out(capsys)
    assert done["status"] == "DONE"
    assert done["check"]["checked"] == 50 and done["check"]["with_differences"] == 0
    assert await db_session.scalar(select(func.count(Article.id))) == 50
    run = await db_session.get(ImportRun, uuid.UUID(run_id))
    assert run.confirmed_by == w.manager.id


async def test_only_a_manager_of_the_journal(ready, storage, tmp_path, capsys):
    w = ready
    path = write(tmp_path / "e.xml", issues=1, per_issue=1, extras=False)
    code = await cli.run(
        [
            "--journal",
            w.journal.short_name,
            "--as",
            w.handler.email,
            "--file",
            str(path),
        ]
    )
    assert code == 2
    assert "isn't a manager" in capsys.readouterr().err
    assert storage == {}
    for argv, message in (
        (
            ["--journal", "nope", "--as", w.manager.email, "--file", str(path)],
            "No journal",
        ),
        (
            [
                "--journal",
                w.journal.short_name,
                "--as",
                "x@example.org",
                "--file",
                str(path),
            ],
            "No user",
        ),
        (
            [
                "--journal",
                w.journal.short_name,
                "--as",
                w.manager.email,
                "--file",
                "/no/such",
            ],
            "No file",
        ),
    ):
        assert await cli.run(argv) == 2
        assert message in capsys.readouterr().err


async def test_a_confirm_with_problems_is_refused(
    ready, db_session, storage, tmp_path, capsys
):
    from app.models import Issue

    w = ready
    db_session.add(Issue(journal_id=w.journal.id, volume=1, number="1", year=2026))
    await db_session.commit()
    path = write(tmp_path / "export.xml", "3.3", issues=1, per_issue=2, extras=False)
    args = ["--journal", w.journal.short_name, "--as", w.manager.email]
    assert await cli.run([*args, "--file", str(path)]) == 0
    run_id = _out(capsys)["id"]
    assert await cli.run([*args, "--confirm", run_id]) == 2
    assert "problems" in capsys.readouterr().err
