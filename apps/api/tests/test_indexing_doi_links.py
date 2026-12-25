"""
"Update DOI links" for an OJS import (tasks/indexing X16; SPEC-ojs-import
R6, criterion 6): one Crossref deposit per imported DOI, with the article's
new landing page. Real database; storage faked; Crossref is httpx mocked.
"""

import uuid

import httpx
import pytest
from sqlalchemy import select, update

from app.core.config import settings
from app.core.secrets import encrypt_secret
from app.indexing.crossref import client as crossref_client
from app.indexing.crossref import deposits
from app.models import Article, ImportItem
from app.models.deposit_attempt import DepositAttempt
from app.models.journal_indexing_settings import JournalIndexingSettings
from app.workers import indexing_tasks
from tests.fixtures.ojs.build import write

from . import test_crossref_task as _x11
from . import test_ojs_import_run as _oi6
from .queued_tasks import on_queued

world, client, ready, stored = _oi6.world, _oi6.client, _oi6.ready, _oi6.stored


@pytest.fixture
def sent(monkeypatch):
    queued = []
    on_queued(
        monkeypatch, indexing_tasks.crossref_deposit, lambda *a: queued.append(a)
    )
    monkeypatch.setattr(settings, "feature_doi_registration", True)
    monkeypatch.setattr(settings, "feature_ojs_importer", True)
    monkeypatch.setattr(settings, "public_web_url", "https://journals.example.org")
    return queued


@pytest.fixture
async def imported(ready, db_session, stored, tmp_path):
    """Three imported articles with DOIs 10.5555/acn.1-3, and Crossref set up."""
    w = ready
    w.journal.issn_online = "2049-3630"
    db_session.add(
        JournalIndexingSettings(
            journal_id=w.journal.id,
            doi_prefix="10.5555",
            crossref_depositor_name="Eco Press",
            crossref_depositor_email="doi@eco.example.org",
            crossref_username="ecop",
            crossref_password_encrypted=encrypt_secret("secret"),
        )
    )
    await db_session.commit()
    path = write(tmp_path / "export.xml", "3.3", issues=1, per_issue=3, extras=False)
    w.run = await _oi6._import(db_session, w, path)
    assert w.run.status == "DONE"
    return w


def _url(w, run_id=None):
    return f"/journals/{w.journal.id}/imports/{run_id or w.run.id}/update-doi-links"


async def _attempts(db):
    return (await db.execute(select(DepositAttempt))).scalars().all()


async def test_one_deposit_per_imported_doi(imported, client, db_session, sent):
    w = imported
    r = await client.post(_url(w))
    assert r.status_code == 200, r.text
    body = r.json()
    assert sorted(x["doi"] for x in body["queued"]) == [
        "10.5555/acn.1",
        "10.5555/acn.2",
        "10.5555/acn.3",
    ]
    assert body["skipped"] == [] and body["other_prefix"] == []
    attempts = await _attempts(db_session)
    assert len(attempts) == 3 and {a.target for a in attempts} == {"CROSSREF"}
    assert len(sent) == 3

    # Again while they're in flight, and once they're registered: nothing new
    again = (await client.post(_url(w))).json()
    assert again["queued"] == []
    assert {s["reason"] for s in again["skipped"]} == {"in progress"}
    await db_session.execute(update(DepositAttempt).values(status="REGISTERED"))
    await db_session.commit()
    again = (await client.post(_url(w))).json()
    assert again["queued"] == []
    assert {s["reason"] for s in again["skipped"]} == {"already updated"}
    assert len(await _attempts(db_session)) == 3


async def test_a_doi_of_another_prefix_isnt_sent(imported, client, db_session, sent):
    w = imported
    item = await db_session.scalar(select(ImportItem).where(ImportItem.ojs_id == "102"))
    await db_session.execute(
        update(Article).where(Article.id == item.article_id).values(doi="10.9999/old.2")
    )
    await db_session.commit()
    body = (await client.post(_url(w))).json()
    assert len(body["queued"]) == 2
    assert body["other_prefix"] == [{"ojs_id": "102", "doi": "10.9999/old.2"}]


async def test_the_deposit_points_at_the_new_page(
    imported, client, db_session, sent, monkeypatch
):
    w = imported
    await client.post(_url(w))
    item = await db_session.scalar(select(ImportItem).where(ImportItem.ojs_id == "101"))
    attempt = await db_session.scalar(
        select(DepositAttempt).where(DepositAttempt.article_id == item.article_id)
    )
    fake = _x11.Crossref(httpx.Response(200, text="<html>SUCCESS</html>"))
    monkeypatch.setattr(crossref_client, "TRANSPORT", httpx.MockTransport(fake))
    assert await deposits.send(db_session, attempt.id) == "poll"
    body = fake.requests[0].content
    assert b"<doi>10.5555/acn.1</doi>" in body
    page = f"https://journals.example.org/j/{w.journal.short_name}/articles/{item.article_id}"
    assert f"<resource>{page}</resource>".encode() in body
    await db_session.refresh(attempt)
    assert attempt.request_summary["doi_assigned"] is False  # the export's DOI, kept


async def test_refusals(imported, client, db_session, sent, monkeypatch):
    w = imported
    assert (await client.post(_url(w, uuid.uuid4()))).status_code == 404
    w.current = w.handler
    assert (await client.post(_url(w))).status_code == 403
    w.current = w.manager
    monkeypatch.setattr(settings, "feature_doi_registration", False)
    r = await client.post(_url(w))
    assert r.status_code == 409 and "turned off" in r.json()["detail"]["detail"]
    monkeypatch.setattr(settings, "feature_doi_registration", True)
    await db_session.execute(update(JournalIndexingSettings).values(doi_prefix=None))
    await db_session.commit()
    r = await client.post(_url(w))
    assert r.status_code == 409 and "DOI prefix" in r.json()["detail"]["detail"]
    assert sent == []


async def test_only_a_finished_run(ready, client, db_session, sent, tmp_path):
    w = ready
    path = write(tmp_path / "e.xml", "3.3", issues=1, per_issue=1, extras=False)
    run_id = await _oi6._ready_run(db_session, w, path)
    db_session.add(
        JournalIndexingSettings(journal_id=w.journal.id, doi_prefix="10.5555")
    )
    await db_session.commit()
    r = await client.post(_url(w, run_id))
    assert r.status_code == 409 and "finished" in r.json()["detail"]["detail"]
