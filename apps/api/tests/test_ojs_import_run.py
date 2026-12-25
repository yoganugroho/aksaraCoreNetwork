"""
Confirming a run and importing it (tasks/ojs-import OI6; SPEC-ojs-import R1,
R4, R7; criteria 1-3). Real database (create_all); storage is faked. The
export is the OI2 fixture, dry-run by OI4 before each import.
"""

import uuid

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.models import Article, ArticleText, ImportItem, ImportRun, Issue
from app.models.domain_event import DomainEvent
from app.ojs_import import planner, runner
from app.publishing import events, service
from app.schemas.publishing import ArticleEdit
from app.services.storage_service import StorageService
from app.workers import import_tasks
from tests.fixtures.ojs.build import write

from . import test_publishing_articles as _pb2
from .queued_tasks import on_queued

world, client, ready, stored = _pb2.world, _pb2.client, _pb2.ready, _pb2.stored
BASE = "https://old.example.org/index.php/eco"


@pytest.fixture
def export_file(tmp_path):
    return write(tmp_path / "export.xml", "3.3")


@pytest.fixture
def queued(monkeypatch):
    sent = []
    on_queued(monkeypatch, import_tasks.run_import, sent.append)
    monkeypatch.setattr(settings, "feature_ojs_importer", True)
    return sent


async def _ready_run(db, w, path) -> uuid.UUID:
    run = ImportRun(journal_id=w.journal.id, file_key="k", created_by=w.manager.id)
    db.add(run)
    await db.commit()
    run_id = run.id
    run = await planner.dry_run(db, run_id, path, ojs_base_url=BASE)
    assert run.status == "READY"
    return run_id


async def _import(db, w, path) -> ImportRun:
    """Dry run, confirm and import, as the API and the worker do."""
    run_id = await _ready_run(db, w, path)
    await runner.confirm(db, w.journal.id, run_id, w.manager)
    return await runner.run_import(db, run_id, path)


async def _count(db, model, *where):
    return await db.scalar(select(func.count()).select_from(model).where(*where))


async def _events(db, type_):
    return await _count(db, DomainEvent, DomainEvent.type == type_)


# ── Confirming (the API) ──────────────────────────────────────────────────


async def test_confirm_queues_the_import(
    ready, client, db_session, export_file, queued
):
    w = ready
    run_id = await _ready_run(db_session, w, export_file)
    r = await client.post(f"/journals/{w.journal.id}/imports/{run_id}/confirm")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "IMPORTING"
    assert queued == [str(run_id)]
    run = await db_session.get(ImportRun, run_id)
    await db_session.refresh(run)
    assert run.confirmed_by == w.manager.id and run.confirmed_at is not None
    # once only
    r = await client.post(f"/journals/{w.journal.id}/imports/{run_id}/confirm")
    assert r.status_code == 409


async def test_confirm_refusals(ready, client, db_session, export_file, queued):
    w = ready
    url = f"/journals/{w.journal.id}/imports"
    parsing = ImportRun(journal_id=w.journal.id, file_key="k")
    db_session.add(parsing)
    await db_session.commit()
    assert (await client.post(f"{url}/{parsing.id}/confirm")).status_code == 409
    assert (await client.post(f"{url}/{uuid.uuid4()}/confirm")).status_code == 404

    db_session.add(Issue(journal_id=w.journal.id, volume=1, number="1", year=2026))
    await db_session.commit()
    blocked = await _ready_run(db_session, w, export_file)  # a clashing issue
    r = await client.post(f"{url}/{blocked}/confirm")
    assert r.status_code == 409 and "problems" in r.json()["detail"]["detail"]

    w.current = w.handler
    assert (await client.post(f"{url}/{blocked}/confirm")).status_code == 403
    w.current = w.manager
    settings.feature_ojs_importer = False
    assert (await client.post(f"{url}/{blocked}/confirm")).status_code == 404
    assert queued == []


# ── Importing ─────────────────────────────────────────────────────────────


async def test_the_fixture_imports(ready, db_session, stored, export_file):
    w = ready
    run = await _import(db_session, w, export_file)
    assert run.status == "DONE", run.report.get("failure")
    assert run.report["result"]["issues"] == {"import": 5}
    assert run.report["result"]["articles"] == {"import": 50}

    assert await _count(db_session, Issue, Issue.status == "PUBLISHED") == 5
    assert (
        await _count(
            db_session,
            Article,
            Article.source == "OJS_IMPORT",
            Article.status == "PUBLISHED",
        )
        == 50
    )
    # one PDF per article; the HTML galley was never stored
    assert len(stored) == 50
    assert all(data.startswith(b"%PDF-") for data in stored.values())
    items = (await db_session.execute(select(ImportItem))).scalars().all()
    assert len(items) == 55
    for item in items:
        assert item.run_id == run.id
        if item.ojs_type == "ARTICLE":
            article = await db_session.get(Article, item.article_id)
            assert item.imported_updated_at == article.updated_at
    a101 = next(i for i in items if i.ojs_id == "101")
    assert a101.ojs_url == f"{BASE}/article/view/101"
    assert await _events(db_session, events.ARTICLE_PUBLISHED) == 50
    assert await _events(db_session, events.ISSUE_PUBLISHED) == 5


async def test_running_it_again_changes_nothing(ready, db_session, stored, export_file):
    w = ready
    await _import(db_session, w, export_file)
    stamps = dict(
        (await db_session.execute(select(Article.id, Article.updated_at))).all()
    )
    again = await _import(db_session, w, export_file)
    assert again.status == "DONE"
    assert again.report["result"]["articles"] == {"unchanged": 50}
    assert again.report["result"]["issues"] == {"existing": 5}
    assert (
        dict((await db_session.execute(select(Article.id, Article.updated_at))).all())
        == stamps
    )
    assert await _count(db_session, Article) == 50
    assert await _count(db_session, ImportItem) == 55
    assert await _events(db_session, events.ARTICLE_UPDATED) == 0
    assert len(stored) == 50


async def test_a_local_edit_is_kept(ready, db_session, stored, export_file):
    w = ready
    await _import(db_session, w, export_file)
    item = await db_session.scalar(select(ImportItem).where(ImportItem.ojs_id == "104"))
    article_id = item.article_id
    await service.edit_article(
        db_session,
        article_id,
        w.manager,
        ArticleEdit(texts=[{"language": "en", "title": "Retitled here"}]),
    )
    again = await _import(db_session, w, export_file)
    assert again.report["result"]["articles"] == {"unchanged": 49, "changed_locally": 1}
    (skipped,) = again.report["result"]["skipped"]
    assert skipped["ojs_id"] == "104" and "edited here" in skipped["reason"]
    title = await db_session.scalar(
        select(ArticleText.title).where(ArticleText.article_id == article_id)
    )
    assert title == "Retitled here"


async def test_nothing_missing_from_the_export_is_touched(
    ready, db_session, stored, export_file, tmp_path
):
    w = ready
    await _import(db_session, w, export_file)
    one_issue = write(tmp_path / "one.xml", "3.3", issues=1)
    again = await _import(db_session, w, one_issue)
    assert again.status == "DONE"
    assert await _count(db_session, Article, Article.status == "PUBLISHED") == 50


async def test_a_failure_stops_and_a_re_run_finishes(
    ready, db_session, stored, export_file, monkeypatch
):
    w = ready
    real, calls = service.import_article, []

    async def failing(*args, **kwargs):
        calls.append(1)
        if len(calls) == 20:
            raise RuntimeError("the disk is full")
        return await real(*args, **kwargs)

    monkeypatch.setattr(service, "import_article", failing)
    run = await _import(db_session, w, export_file)
    assert run.status == "FAILED"
    failure = run.report["failure"]
    assert failure["ojs_type"] == "ARTICLE"
    assert "the disk is full" in failure["error"]
    assert await _count(db_session, Article) == 19  # what was written stays
    assert await _count(db_session, ImportItem, ImportItem.ojs_type == "ARTICLE") == 19

    monkeypatch.setattr(service, "import_article", real)
    for obj in (w.journal, w.manager):  # the runner's rollback expired them
        await db_session.refresh(obj)
    again = await _import(db_session, w, export_file)
    assert again.status == "DONE"
    assert again.report["result"]["articles"] == {"unchanged": 19, "import": 31}
    assert await _count(db_session, Article) == 50
    assert await _count(db_session, ImportItem) == 55


async def test_only_an_importing_run_is_run(ready, db_session, export_file):
    run_id = await _ready_run(db_session, ready, export_file)
    with pytest.raises(ValueError, match="IMPORTING"):
        await runner.run_import(db_session, run_id, export_file)


async def test_the_worker_task_reads_the_export_from_storage(
    ready, db_session, stored, export_file, monkeypatch
):
    w = ready
    run_id = await _ready_run(db_session, w, export_file)
    await runner.confirm(db_session, w.journal.id, run_id, w.manager)
    data = export_file.read_bytes()
    fetched = []

    def open_object(self, key):
        fetched.append(key)
        return iter([data[i : i + 65536] for i in range(0, len(data), 65536)]), len(
            data
        )

    monkeypatch.setattr(StorageService, "open_object", open_object)
    assert await import_tasks._run(run_id) == "DONE"
    assert fetched == ["k"]
    assert await _count(db_session, Article) == 50
