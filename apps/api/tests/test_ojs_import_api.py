"""
The OJS import API (tasks/ojs-import OI8; SPEC-ojs-import R1): upload,
list and read runs. Real database (create_all); storage is faked. The dry
run the upload queues is run here directly, as the worker would.
"""

import tracemalloc
import uuid

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.models import ImportRun
from app.ojs_import import planner, runs
from app.services.storage_service import StorageService
from app.workers import import_tasks
from tests.fixtures.ojs.build import write

from . import test_publishing_articles as _pb2
from .queued_tasks import on_queued

world, client, ready = _pb2.world, _pb2.client, _pb2.ready
BASE = "https://old.example.org/index.php/eco"


@pytest.fixture
def storage(monkeypatch):
    """Keeps uploads by key, read in chunks as boto3 does."""
    objects: dict[str, bytes] = {}

    def upload(self, key, f, content_type):
        parts = []
        while chunk := f.read(1024 * 1024):
            parts.append(len(chunk))
        objects[key] = sum(parts)
        f.seek(0)
        objects[key + ":head"] = f.read(64)
        return key

    def open_object(self, key):
        raise AssertionError("not used here")

    monkeypatch.setattr(StorageService, "__init__", lambda self: None)
    monkeypatch.setattr(StorageService, "upload", upload)
    monkeypatch.setattr(StorageService, "open_object", open_object)
    return objects


@pytest.fixture
def queued(monkeypatch):
    sent = []
    on_queued(monkeypatch, import_tasks.dry_run, sent.append)
    monkeypatch.setattr(settings, "feature_ojs_importer", True)
    return sent


def _chunks(path, size=64 * 1024):
    async def gen():
        with open(path, "rb") as f:
            while chunk := f.read(size):
                yield chunk

    return gen()


async def _upload(client, w, path, **params):
    return await client.post(
        f"/journals/{w.journal.id}/imports",
        params=params,
        content=_chunks(path),
        headers={"Content-Type": "application/xml"},
    )


async def test_upload_stores_and_queues_the_dry_run(
    ready, client, db_session, storage, queued, tmp_path
):
    w = ready
    path = write(tmp_path / "export.xml", "3.3")
    r = await _upload(client, w, path, ojs_base_url=BASE)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "PARSING"
    run_id = uuid.UUID(body["id"])
    assert queued == [str(run_id)]
    run = await db_session.get(ImportRun, run_id)
    assert run.created_by == w.manager.id
    assert run.file_key == f"journals/{w.journal.id}/imports/{run_id}.xml"
    assert storage[run.file_key] == path.stat().st_size
    assert storage[run.file_key + ":head"].startswith(b"<?xml")

    # the worker's dry run, then the report through the API
    await planner.dry_run(db_session, run_id, path)
    one = (await client.get(f"/journals/{w.journal.id}/imports/{run_id}")).json()
    assert one["status"] == "READY"
    assert one["report"]["summary"]["articles"] == {"import": 50}
    assert one["report"]["ojs_base_url"] == BASE  # kept from the upload
    listed = (await client.get(f"/journals/{w.journal.id}/imports")).json()
    assert [x["id"] for x in listed] == [str(run_id)]
    assert listed[0]["summary"]["articles"] == {"import": 50}
    assert "report" not in listed[0]


async def test_too_big_is_413_and_leaves_nothing(
    ready, client, db_session, storage, queued, tmp_path, monkeypatch
):
    monkeypatch.setattr(runs, "MAX_UPLOAD", 10_000)
    path = write(tmp_path / "export.xml", "3.3", issues=1, per_issue=10)
    r = await _upload(client, ready, path)
    assert r.status_code == 413
    assert storage == {} and queued == []
    assert await db_session.scalar(select(func.count(ImportRun.id))) == 0


async def test_an_empty_upload_is_refused(ready, client, storage, queued):
    r = await client.post(f"/journals/{ready.journal.id}/imports", content=b"")
    assert r.status_code == 422
    assert storage == {}


async def test_who_and_when(ready, client, db_session, storage, queued, tmp_path):
    w = ready
    path = write(tmp_path / "e.xml", issues=1, per_issue=1, extras=False)
    url = f"/journals/{w.journal.id}/imports"
    for who in (w.handler, w.author):
        w.current = who
        assert (await _upload(client, w, path)).status_code == 403
        assert (await client.get(url)).status_code == 403
    w.current = w.manager
    assert (await client.get(f"{url}/{uuid.uuid4()}")).status_code == 404
    settings.feature_ojs_importer = False
    assert (await client.get(url)).status_code == 404
    assert (await _upload(client, w, path)).status_code == 404


async def test_the_upload_isnt_held_in_memory(ready, client, storage, queued, tmp_path):
    path = write(
        tmp_path / "big.xml", "3.3", issues=2, per_issue=10, galley_bytes=1024 * 1024
    )
    assert path.stat().st_size > 25 * 1024 * 1024
    tracemalloc.start()
    try:
        r = await _upload(client, ready, path)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert r.status_code == 201
    assert peak < 8 * 1024 * 1024, peak
