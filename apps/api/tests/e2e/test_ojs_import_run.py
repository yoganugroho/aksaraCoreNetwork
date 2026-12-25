"""
The OJS import run (SPEC-ojs-import; task OI10), over HTTP, with the real
worker functions run where the API would queue them:

1. upload the 50-article OJS 3.3 fixture → dry run → READY, nothing to fix
2. confirm → import → field-by-field check: DONE, no differences
3. the events are delivered as the worker would: indexing is on, with
   auto-deposit, and still nothing is deposited (criterion 6)
4. signed out: the public issues, article pages and PDFs serve the import
5. the same export again: every article unchanged (criterion 2)
6. one article edited here, then the export again: skipped, with the reason
   (criterion 3)
7. a hand-made issue clashing with a new one in a larger export blocks the
   confirm (criterion 5)
8. "Update DOI links" (indexing X16) deposits each imported DOI once, with
   the article's new page; a second click sends nothing (criterion 6)

Runs for the OJS 3.3 and the OJS 2.4 fixture (OI11's reader; its articles
1–20 have no license, so a journal default is filled before confirming,
OI12), each with AI off and on: the module uses none, so nothing differs.
Storage is a dict; Crossref is httpx mocked.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import func, select, update

from app.core.config import settings
from app.core.secrets import encrypt_secret
from app.indexing.crossref import client as crossref_client
from app.indexing.crossref import deposits
from app.models import Article
from app.models.deposit_attempt import DepositAttempt
from app.models.domain_event import EventOutbox, OutboxStatus
from app.models.journal import Journal
from app.models.journal_indexing_settings import JournalIndexingSettings
from app.services.storage_service import StorageService
from app.workers import event_tasks, import_tasks, indexing_tasks
from tests.fixtures.ojs.build import write

from .. import test_crossref_task as _x11
from .. import test_publishing_articles as _pb2
from ..queued_tasks import on_queued

world, client, ready, stored = _pb2.world, _pb2.client, _pb2.ready, _pb2.stored
BASE = "https://old.example.org/index.php/eco"
CC_BY = "https://creativecommons.org/licenses/by/4.0/"

# What differs by version: the version found, the first article's key (OJS 2
# exports have no ids, so it is the DOI) and its title (no subtitle in 2.4)
VERSIONS = {
    "3.3": ("3.3–3.4", "101", "Article 1: soils & <roots> v2: A subtitle 1"),
    "2.4": ("2.4.8", "10.5555/acn.1", "Article 1: soils & <roots>"),
}


@pytest.fixture(autouse=True)
def readable(monkeypatch, stored):
    """Reading back what was stored (the worker fetches the export)."""

    def open_object(self, key):
        data = stored[key]
        return iter([data[i : i + 65536] for i in range(0, len(data), 65536)]), len(
            data
        )

    monkeypatch.setattr(StorageService, "open_object", open_object)


@pytest.fixture
def queued(monkeypatch):
    """What the API and the event handlers queue, instead of Redis."""
    q: dict[str, list] = {"dry_run": [], "run_import": [], "deposits": []}
    on_queued(monkeypatch, import_tasks.dry_run, q["dry_run"].append)
    on_queued(monkeypatch, import_tasks.run_import, q["run_import"].append)
    for task in (indexing_tasks.crossref_deposit, indexing_tasks.doaj_push):
        on_queued(monkeypatch, task, lambda *a: q["deposits"].append(a))
    return q


@pytest.fixture
def no_crossref(monkeypatch):
    calls = []

    def refuse(request):
        calls.append(request)
        raise AssertionError(f"Crossref was called: {request.url}")

    monkeypatch.setattr(crossref_client, "TRANSPORT", httpx.MockTransport(refuse))
    return calls


class Run:
    def __init__(self, w, client, db, queued):
        self.w, self.client, self.db, self.queued = w, client, db, queued
        self.imports = f"/journals/{w.journal.id}/imports"

    async def call(self, method, url, expect=200, **kw):
        r = await self.client.request(method, url, **kw)
        assert r.status_code == expect, (method, url, r.text)
        return r

    async def dry_run(self, path) -> dict:
        """Upload, then the worker's dry run. Returns the run as the API shows it."""
        body = path.read_bytes()
        r = await self.call(
            "POST",
            self.imports,
            201,
            params={"ojs_base_url": BASE},
            content=body,
            headers={"Content-Type": "application/xml"},
        )
        run_id = r.json()["id"]
        assert self.queued["dry_run"][-1] == run_id
        assert await import_tasks._dry_run(uuid.UUID(run_id)) == "READY"
        return (await self.call("GET", f"{self.imports}/{run_id}")).json()

    async def fill(self, run_id, body) -> dict:
        """Save fills; the API queues the dry run again, the worker runs it."""
        await self.call("PUT", f"{self.imports}/{run_id}/fills", json=body)
        assert self.queued["dry_run"][-1] == run_id
        assert await import_tasks._dry_run(uuid.UUID(run_id)) == "READY"
        return (await self.call("GET", f"{self.imports}/{run_id}")).json()

    async def confirm(self, run_id) -> dict:
        r = await self.call("POST", f"{self.imports}/{run_id}/confirm")
        assert r.json()["status"] == "IMPORTING"
        assert self.queued["run_import"][-1] == run_id
        assert await import_tasks._run(uuid.UUID(run_id)) == "DONE"
        return (await self.call("GET", f"{self.imports}/{run_id}")).json()

    async def deliver_events(self) -> int:
        """Every pending outbox row through the events worker's own task."""
        ids = (
            (
                await self.db.execute(
                    select(EventOutbox.id).where(
                        EventOutbox.status == OutboxStatus.PENDING
                    )
                )
            )
            .scalars()
            .all()
        )
        for outbox_id in ids:
            event_tasks.deliver_event(str(outbox_id))
        return len(ids)


def _rows(report) -> dict:
    return {a["ojs_id"]: a for i in report["issues"] for a in i["articles"]}


@pytest.mark.parametrize("version", list(VERSIONS))
@pytest.mark.parametrize("mode", ["ai_off", "ai_on"])
async def test_ojs_import_run(
    ready, client, db_session, monkeypatch, queued, no_crossref, tmp_path, mode, version
):
    found, key, title = VERSIONS[version]
    w = ready
    monkeypatch.setattr(settings, "feature_ai_reviewer", mode == "ai_on")
    monkeypatch.setattr(settings, "feature_ojs_importer", True)
    # Indexing fully on, so a deposit would happen if the import didn't skip it
    monkeypatch.setattr(settings, "feature_doi_registration", True)
    db_session.add(
        JournalIndexingSettings(
            journal_id=w.journal.id,
            doi_prefix="10.5555",
            crossref_auto_deposit=True,
            doaj_auto_deposit=True,
        )
    )
    await db_session.commit()
    run = Run(w, client, db_session, queued)
    export = write(tmp_path / "export.xml", version)

    # 1. Upload and dry run
    dry = await run.dry_run(export)
    assert dry["status"] == "READY" and dry["ojs_version"] == found
    assert dry["report"]["can_confirm"] is True
    assert dry["report"]["summary"]["articles"] == {"import": 50}
    assert await db_session.scalar(select(func.count(Article.id))) == 0

    # 1b. OJS 2.4: twenty articles have no license; a journal default fills them
    if version == "2.4":
        unlicensed = {
            k
            for k, a in _rows(dry["report"]).items()
            if "no_license" in [x["kind"] for x in a["warnings"]]
        }
        assert unlicensed == {f"10.5555/acn.{n}" for n in range(1, 21)}
        default = {"from_year": 2021, "to_year": 2021, "license_url": CC_BY}
        dry = await run.fill(dry["id"], {"license_defaults": [default]})
        rows = _rows(dry["report"])
        for k, a in rows.items():
            assert "no_license" not in [x["kind"] for x in a["warnings"]]
            sources = [(f["field"], f["source"]) for f in a["filled"]]
            assert sources == ([("license_url", "default")] if k in unlicensed else [])
        assert dry["report"]["can_confirm"] is True

    # 2. Confirm, import, check
    done = await run.confirm(dry["id"])
    assert done["report"]["result"]["articles"] == {"import": 50}
    assert done["report"]["check"]["checked"] == 50
    assert done["report"]["check"]["with_differences"] == 0
    assert len(done["report"]["dois"]["articles"]) == 50

    # 3. The events, delivered: indexing skips imported articles
    assert await run.deliver_events() > 0
    assert await db_session.scalar(select(func.count(DepositAttempt.id))) == 0
    assert queued["deposits"] == [] and no_crossref == []

    # 4. Signed out, the public site serves the import
    w.current = None
    public = f"/public/journals/{w.journal.short_name}"
    issues = (await run.call("GET", f"{public}/issues")).json()
    assert len(issues) == 5
    first = await db_session.scalar(
        select(Article.id).where(Article.doi == "10.5555/acn.1")
    )
    page = (await run.call("GET", f"{public}/articles/{first}")).json()
    assert page["status"] == "PUBLISHED"
    assert {t["language"]: t["title"] for t in page["texts"]}["en"] == title
    if version == "2.4":  # the filled license is what the public page shows
        assert page["license_url"] == CC_BY
    pdf = await run.call("GET", f"{public}/articles/{first}/pdf")
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF-")
    w.current = w.manager

    # 5. The same export again: nothing changes
    again = await run.dry_run(export)
    assert again["report"]["summary"]["articles"] == {"unchanged": 50}
    again = await run.confirm(again["id"])
    assert again["report"]["result"]["articles"] == {"unchanged": 50}
    assert await db_session.scalar(select(func.count(Article.id))) == 50

    # 6. One article edited here: the next run leaves it alone and says why
    await run.call(
        "PUT",
        f"/articles/{first}",
        json={"texts": [{"language": "en", "title": "Retitled by the editor"}]},
    )
    edited = await run.dry_run(export)
    rows = _rows(edited["report"])
    assert rows[key]["action"] == "changed_locally"
    assert "edited here" in rows[key]["reason"]
    edited = await run.confirm(edited["id"])
    assert edited["report"]["result"]["articles"] == {
        "unchanged": 49,
        "changed_locally": 1,
    }
    w.current = None
    page = (await run.call("GET", f"{public}/articles/{first}")).json()
    assert page["texts"][0]["title"] == "Retitled by the editor"
    w.current = w.manager

    # 7. A hand-made issue that clashes with a new one blocks the confirm
    await run.call(
        "POST",
        f"/journals/{w.journal.id}/issues",
        201,
        json={"volume": 2, "number": "6", "year": 2026},
    )
    bigger = write(tmp_path / "six.xml", version, issues=6)
    blocked = await run.dry_run(bigger)
    assert blocked["report"]["can_confirm"] is False
    sixth = blocked["report"]["issues"][5]
    assert [p["kind"] for p in sixth["problems"]] == ["issue_exists"]
    await run.call("POST", f"{run.imports}/{blocked['id']}/confirm", 409)

    # Nothing anywhere called Crossref or queued a deposit
    await run.deliver_events()
    assert await db_session.scalar(select(func.count(DepositAttempt.id))) == 0
    assert queued["deposits"] == [] and no_crossref == []

    # 8. "Update DOI links" (indexing X16): each imported DOI once, new page
    # By query: the PDF download above closed the session w.journal came from
    await db_session.execute(
        update(Journal)
        .where(Journal.id == w.journal.id)
        .values(issn_online="2049-3630")
    )
    await db_session.execute(
        update(JournalIndexingSettings)
        .where(JournalIndexingSettings.journal_id == w.journal.id)
        .values(
            crossref_depositor_name="Eco Press",
            crossref_depositor_email="doi@eco.example.org",
            crossref_username="ecop",
            crossref_password_encrypted=encrypt_secret("secret"),
        )
    )
    await db_session.commit()
    links = f"{run.imports}/{done['id']}/update-doi-links"
    sent = (await run.call("POST", links)).json()
    assert len(sent["queued"]) == 50 and len(queued["deposits"]) == 50
    assert len({x["doi"] for x in sent["queued"]}) == 50
    again = (await run.call("POST", links)).json()
    assert again["queued"] == [] and len(again["skipped"]) == 50
    assert len(queued["deposits"]) == 50  # nothing sent twice

    monkeypatch.setattr(settings, "public_web_url", "https://journals.example.org")
    fake = _x11.Crossref(httpx.Response(200, text="<html>SUCCESS</html>"))
    monkeypatch.setattr(crossref_client, "TRANSPORT", httpx.MockTransport(fake))
    one = sent["queued"][0]
    outcome = await deposits.send(db_session, uuid.UUID(one["attempt_id"]))
    attempt = await db_session.get(DepositAttempt, uuid.UUID(one["attempt_id"]))
    await db_session.refresh(attempt)
    assert outcome == "poll", attempt.messages
    assert f"<doi>{one['doi']}</doi>".encode() in fake.requests[0].content
    assert (
        b"/j/" + w.journal.short_name.encode() + b"/articles/"
        in fake.requests[0].content
    )
