"""
DOAJ article push (task X12): the payload against DOAJ's documented
IncomingAPIArticle rules (API v4), the push service with DOAJ replaced by an
httpx.MockTransport, the handler, and that the API key never reaches a log.
Builds on the X10 fixture article and the X11 world.
"""

import copy
import json
import logging
import re
import uuid

import httpx
import pytest
from celery.exceptions import Retry
from sqlalchemy import select

from app.core.config import settings
from app.core.secrets import encrypt_secret
from app.indexing import deposit_events
from app.indexing.crossref import client as crossref_client
from app.indexing.crossref import deposits
from app.indexing.doaj import client, push
from app.indexing.doaj.payload import build, preflight
from app.models import DepositAttempt, JournalIndexingSettings
from app.workers import indexing_tasks

from . import test_crossref_task as _x11
from .test_crossref_xml import ARTICLE
from .queued_tasks import on_queued

world, crossref_on, sync_db, no_outbox_delivery = (
    _x11.world,
    _x11.crossref_on,
    _x11.sync_db,
    _x11.no_outbox_delivery,
)
_attempt, _reload, _event, _handle = (
    _x11._attempt,
    _x11._reload,
    _x11._event,
    _x11._handle,
)
KEY = "doaj-key-0123456789abcdef"
DOAJ_ID = "a1b2c3d4e5f6"

# ── DOAJ's incoming article rules (https://doaj.org/docs/api/, IncomingAPIArticle)

_ORCID = re.compile(r"^https://orcid\.org/\d{4}-\d{4}-\d{4}-\d{3}[\dX]$")
_ALLOWED = {
    "bibjson": {
        "title",
        "abstract",
        "year",
        "month",
        "author",
        "identifier",
        "journal",
        "keywords",
        "link",
        "subject",
    },
    "author": {"name", "affiliation", "orcid_id"},
    "journal": {
        "volume",
        "number",
        "start_page",
        "end_page",
        "title",
        "publisher",
        "country",
        "language",
    },
    "link": {"type", "url", "content_type"},
}


def assert_doaj_article(payload):
    """What DOAJ's API checks on create (v4): fails like DOAJ would."""
    json.dumps(payload)  # JSON-serialisable
    assert set(payload) <= {"admin", "bibjson"} and "bibjson" in payload
    bib = payload["bibjson"]
    assert set(bib) <= _ALLOWED["bibjson"], set(bib) - _ALLOWED["bibjson"]
    assert isinstance(bib["title"], str) and bib["title"]
    types = [i["type"] for i in bib["identifier"]]
    assert all(set(i) == {"type", "id"} and i["id"] for i in bib["identifier"])
    assert set(types) <= {"doi", "pissn", "eissn"} and {"pissn", "eissn"} & set(types)
    issns = {i["type"]: i["id"] for i in bib["identifier"]}
    assert issns.get("pissn") != issns.get("eissn")
    for author in bib.get("author", []):
        assert set(author) <= _ALLOWED["author"] and author["name"]
        if "orcid_id" in author:
            assert _ORCID.match(author["orcid_id"])
    assert set(bib.get("journal", {})) <= _ALLOWED["journal"]
    assert all(isinstance(v, str) for v in bib.get("journal", {}).values())
    for link in bib.get("link", []):
        assert set(link) <= _ALLOWED["link"] and link["type"] == "fulltext"
        assert link.get("content_type", "HTML") in {"PDF", "HTML", "ePUB", "XML"}
    assert all(isinstance(k, str) for k in bib.get("keywords", []))
    for key in ("year", "month"):
        assert key not in bib or isinstance(bib[key], str)


# ── The payload ───────────────────────────────────────────────────────────


def test_a_full_article():
    payload = build(ARTICLE)
    assert_doaj_article(payload)
    assert payload == {
        "bibjson": {
            "title": "Soil <carbon> & roots",
            "abstract": "Cover crops add carbon & nitrogen.",
            "keywords": ["soil"],
            "year": "2024",
            "month": "5",
            "identifier": [
                {"type": "doi", "id": "10.5555/eco.1"},
                {"type": "eissn", "id": "2049-3630"},
            ],
            "author": [
                {
                    "name": "Ana Núñez",
                    "affiliation": "Soil Lab; Field Station",
                    "orcid_id": "https://orcid.org/0000-0002-1825-0097",
                },
                {"name": "田中 博"},
            ],
            "journal": {
                "volume": "3",
                "number": "2",
                "start_page": "10",
                "end_page": "19",
            },
            "link": [
                {"type": "fulltext", "url": ARTICLE["url"], "content_type": "HTML"}
            ],
        }
    }


def test_a_sparse_article_with_an_article_number():
    sparse = copy.deepcopy(ARTICLE)
    sparse.update(
        doi=None,
        contributors=[],
        first_page=None,
        last_page=None,
        article_number="e1042",
        issue={"volume": None, "number": None, "year": 2024, "published_at": None},
        texts=[{"language": "en", "title": "Short", "abstract": None, "keywords": []}],
    )
    payload = build(sparse)
    assert_doaj_article(payload)
    assert payload["bibjson"]["journal"] == {"start_page": "e1042"}
    assert "abstract" not in payload["bibjson"] and "keywords" not in payload["bibjson"]


@pytest.mark.parametrize(
    ("change", "key_set", "expected"),
    [
        ({}, False, "No DOAJ API key"),
        ({"journal": {**ARTICLE["journal"], "issn_online": None}}, True, "no ISSN"),
        (
            {"journal": {**ARTICLE["journal"], "issn_print": "2049-3630"}},
            True,
            "print and online ISSN are the same",
        ),
        ({"texts": []}, True, "no title"),
        ({"status": "WITHDRAWN"}, True, "Only a published article"),
    ],
)
def test_preflight(change, key_set, expected):
    assert preflight(ARTICLE, True) == []
    problems = preflight({**copy.deepcopy(ARTICLE), **change}, key_set)
    assert len(problems) == 1 and expected in problems[0], problems


# ── Pushing ───────────────────────────────────────────────────────────────


class Doaj:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests: list[httpx.Request] = []

    def __call__(self, request):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def doaj(monkeypatch):
    def install(*answers):
        fake = Doaj(*answers)
        monkeypatch.setattr(client, "TRANSPORT", httpx.MockTransport(fake))
        return fake

    return install


@pytest.fixture
async def keyed(world, db_session):
    journal, article = world
    row = await db_session.get(JournalIndexingSettings, journal.id)
    row.doaj_api_key_encrypted = encrypt_secret(KEY)
    row.doaj_auto_deposit = True
    article.doi = "10.5555/eco.7"
    await db_session.commit()
    return world


def _created(doaj_id=DOAJ_ID):
    body = {"id": doaj_id, "location": f"/api/articles/{doaj_id}", "status": "created"}
    return httpx.Response(201, json=body)


async def _doaj_attempt(db, article):
    attempt = DepositAttempt(article_id=article.id, target="DOAJ")
    db.add(attempt)
    await db.commit()
    return attempt


async def test_the_first_push_creates_and_keeps_doajs_id(db_session, keyed, doaj):
    _, article = keyed
    fake = doaj(_created())
    attempt = await _doaj_attempt(db_session, article)
    await push.send(db_session, attempt.id)
    await _reload(db_session, attempt)
    assert (attempt.status, attempt.remote_id) == ("REGISTERED", DOAJ_ID)
    assert attempt.request_summary["operation"] == "create"
    [request] = fake.requests
    assert request.method == "POST"
    assert request.url.path == "/api/articles"
    assert request.url.params["api_key"] == KEY
    sent = json.loads(request.content)
    assert_doaj_article(sent)
    assert {"type": "doi", "id": "10.5555/eco.7"} in sent["bibjson"]["identifier"]
    stored = json.dumps(attempt.request_summary) + (attempt.response_log or "")
    assert KEY not in stored


async def test_republishing_updates_the_same_doaj_record(db_session, keyed, doaj):
    _, article = keyed
    fake = doaj(_created(), httpx.Response(204))
    first = await _doaj_attempt(db_session, article)
    await push.send(db_session, first.id)
    second = await _doaj_attempt(db_session, article)
    await push.send(db_session, second.id)
    await _reload(db_session, second)
    assert (second.status, second.remote_id) == ("REGISTERED", DOAJ_ID)
    assert [r.method for r in fake.requests] == ["POST", "PUT"]
    assert fake.requests[1].url.path == f"/api/articles/{DOAJ_ID}"


async def test_an_update_for_a_record_doaj_dropped_creates_it_again(
    db_session, keyed, doaj
):
    _, article = keyed
    fake = doaj(_created(), httpx.Response(404), _created("new-id"))
    await push.send(db_session, (await _doaj_attempt(db_session, article)).id)
    again = await _doaj_attempt(db_session, article)
    await push.send(db_session, again.id)
    assert (await _reload(db_session, again)).remote_id == "new-id"
    assert [r.method for r in fake.requests] == ["POST", "PUT", "POST"]


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refused_key_says_to_check_it(db_session, keyed, doaj, status):
    _, article = keyed
    doaj(httpx.Response(status, json={"status": "forbidden", "error": "nope"}))
    attempt = await _doaj_attempt(db_session, article)
    await push.send(db_session, attempt.id)
    await _reload(db_session, attempt)
    assert attempt.status == "FAILED"
    assert "Check your DOAJ API key" in attempt.messages[0]
    assert "forbidden" in attempt.response_log  # DOAJ's own words kept


async def test_a_validation_error_keeps_doajs_text(db_session, keyed, doaj):
    _, article = keyed
    doaj(httpx.Response(400, json={"status": "bad_request", "error": "Field 'x' bad"}))
    attempt = await _doaj_attempt(db_session, article)
    await push.send(db_session, attempt.id)
    await _reload(db_session, attempt)
    assert attempt.status == "FAILED" and "Field 'x' bad" in attempt.messages[0]


async def test_a_network_error_propagates(db_session, keyed, doaj):
    _, article = keyed
    doaj(httpx.ConnectError("down"))
    attempt = await _doaj_attempt(db_session, article)
    with pytest.raises(httpx.ConnectError):
        await push.send(db_session, attempt.id)
    await db_session.rollback()
    assert (await _reload(db_session, attempt)).status == "PENDING"


async def test_without_a_key_nothing_is_sent(db_session, world, doaj):
    _, article = world
    fake = doaj()
    attempt = await _doaj_attempt(db_session, article)
    await push.send(db_session, attempt.id)
    await _reload(db_session, attempt)
    assert attempt.status == "FAILED" and "No DOAJ API key" in attempt.messages[0]
    assert fake.requests == []


def test_the_key_never_reaches_the_log(caplog):
    caplog.set_level(logging.INFO, logger="httpx")
    transport = httpx.MockTransport(lambda r: httpx.Response(200))
    with httpx.Client(transport=transport) as c:
        c.get("https://doaj.org/api/articles/x", params={"api_key": KEY})
        c.get("https://test.crossref.org/servlet/x", params={"usr": "u", "pwd": "pw1"})
    text = caplog.text
    assert "doaj.org" in text  # the request is still logged
    assert KEY not in text and "pw1" not in text
    assert "api_key=[redacted]" in text


# ── Handlers ──────────────────────────────────────────────────────────────


@pytest.fixture
def queued(monkeypatch):
    out = []
    for name, task in (
        ("CROSSREF", indexing_tasks.crossref_deposit),
        ("DOAJ", indexing_tasks.doaj_push),
    ):
        on_queued(monkeypatch, task, lambda a, name=name: out.append((name, a)))
    return out


def _all(sync_db):
    return sync_db.scalars(select(DepositAttempt)).all()


async def test_one_event_starts_both_targets_once(
    db_session, keyed, sync_db, queued, no_outbox_delivery
):
    _, article = keyed
    event_id = await _event(db_session, article)
    for _ in range(2):  # delivered twice
        deposit_events.start_crossref_deposit(
            sync_db, sync_db.get(_x11.DomainEvent, event_id)
        )
        deposit_events.start_doaj_push(sync_db, sync_db.get(_x11.DomainEvent, event_id))
        sync_db.commit()
    assert sorted(a.target for a in _all(sync_db)) == ["CROSSREF", "DOAJ"]
    assert sorted(t for t, _ in queued) == ["CROSSREF", "DOAJ"]


async def test_the_doaj_toggle_is_per_journal(
    db_session, keyed, sync_db, queued, no_outbox_delivery
):
    journal, article = keyed
    row = await db_session.get(JournalIndexingSettings, journal.id)
    row.doaj_auto_deposit = False
    await db_session.commit()
    event_id = await _event(db_session, article)
    deposit_events.start_doaj_push(sync_db, sync_db.get(_x11.DomainEvent, event_id))
    sync_db.commit()
    assert _all(sync_db) == [] and queued == []


async def test_a_doi_crossref_assigned_is_sent_on_to_doaj(
    db_session, keyed, queued, monkeypatch
):
    _, article = keyed
    article.doi = None
    await db_session.commit()
    fake = Doaj(
        httpx.Response(200, text="<html>SUCCESS</html>"),
        httpx.Response(200, text=_x11.SUCCESS_LOG),
    )
    monkeypatch.setattr(crossref_client, "TRANSPORT", httpx.MockTransport(fake))
    attempt = await _attempt(db_session, article)
    assert await deposits.send(db_session, attempt.id) == "poll"
    assert await deposits.check(db_session, attempt.id) == "done"
    [follow_up] = (
        await db_session.scalars(
            select(DepositAttempt).where(DepositAttempt.target == "DOAJ")
        )
    ).all()
    assert follow_up.status == "PENDING"
    assert queued == [("DOAJ", str(follow_up.id))]


def test_doaj_push_retries_a_network_error(monkeypatch):
    def fake_run(fn, *args):
        raise httpx.ConnectTimeout("slow")

    monkeypatch.setattr(indexing_tasks, "_run", fake_run)
    with pytest.raises(Retry) as retry:
        indexing_tasks.doaj_push.apply(args=[str(uuid.uuid4())], throw=True)
    assert retry.value.when == indexing_tasks.SEND_RETRIES[0]


def test_doaj_base_url_is_doajs():
    assert settings.doaj_base_url == "https://doaj.org"
