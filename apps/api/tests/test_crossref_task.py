"""
Crossref deposits (task X11): the attempt service against the real database
with Crossref replaced by an httpx.MockTransport, the event handler with a
sync session as the events worker gives it, and the Celery wrappers' retry
and poll decisions with the service stubbed.
"""

import os
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from celery.exceptions import Retry
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.secrets import encrypt_secret
from app.events import Actor, emit
from app.indexing import deposit_events
from app.indexing.crossref import client, deposits
from app.models import (
    Article,
    ArticleText,
    DepositAttempt,
    DomainEvent,
    Issue,
    Journal,
    JournalIndexingSettings,
)
from app.publishing.events import ARTICLE_PUBLISHED, ARTICLE_UPDATED
from app.workers import indexing_tasks, queue_tasks

from .queued_tasks import on_queued

WHEN = datetime(2024, 5, 1, tzinfo=UTC)
A1 = str(uuid.uuid4())
PASSWORD = "s3cret-pass"
SUCCESS_LOG = """<?xml version="1.0" encoding="UTF-8"?>
<doi_batch_diagnostic status="completed" sp="cs3.crossref.org">
  <submission_id>1430891234</submission_id>
  <batch_id>eco-x</batch_id>
  <record_diagnostic status="Success">
    <doi>10.5555/eco.1</doi>
    <msg>Successfully added</msg>
  </record_diagnostic>
  <batch_data><record_count>1</record_count><success_count>1</success_count>
  <warning_count>0</warning_count><failure_count>0</failure_count></batch_data>
</doi_batch_diagnostic>"""
FAILURE_LOG = SUCCESS_LOG.replace('status="Success"', 'status="Failure"').replace(
    "Successfully added", "Record not processed because submitted version is older"
)
QUEUED_LOG = '<doi_batch_diagnostic status="queued"></doi_batch_diagnostic>'


@pytest.fixture(autouse=True)
def crossref_on(monkeypatch):
    monkeypatch.setattr(settings, "feature_doi_registration", True)
    monkeypatch.setattr(settings, "public_web_url", "https://journals.example.org")
    monkeypatch.setattr(settings, "crossref_base_url", "https://test.crossref.org")


@pytest.fixture
def sent(monkeypatch):
    """Tasks queued after commit, instead of Redis."""
    queued = []
    on_queued(
        monkeypatch, indexing_tasks.crossref_deposit, lambda *a: queued.append(a)
    )
    return queued


class Crossref:
    """A fake Crossref: answers from a list, records each request."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def crossref(monkeypatch):
    def install(*answers):
        fake = Crossref(*answers)
        monkeypatch.setattr(client, "TRANSPORT", httpx.MockTransport(fake))
        return fake

    return install


@pytest.fixture
async def world(db_session):
    journal = Journal(
        name="Journal of Ecology",
        short_name="eco",
        issn_online="2049-3630",
        publisher="Eco Press",
        primary_language="en",
    )
    db_session.add(journal)
    await db_session.flush()
    issue = Issue(
        journal_id=journal.id,
        volume=1,
        year=2024,
        status="PUBLISHED",
        published_at=WHEN,
    )
    db_session.add_all(
        [
            issue,
            JournalIndexingSettings(
                journal_id=journal.id,
                doi_prefix="10.5555",
                crossref_depositor_name="Eco Press",
                crossref_depositor_email="doi@eco.example.org",
                crossref_username="ecop",
                crossref_password_encrypted=encrypt_secret(PASSWORD),
                crossref_auto_deposit=True,
            ),
        ]
    )
    await db_session.flush()
    article = Article(
        journal_id=journal.id,
        issue_id=issue.id,
        source="MANUAL",
        status="PUBLISHED",
        published_at=WHEN,
    )
    db_session.add(article)
    await db_session.flush()
    db_session.add(
        ArticleText(article_id=article.id, language="en", title="Soil carbon")
    )
    await db_session.commit()
    return journal, article


async def _attempt(db, article, **kw):
    attempt = DepositAttempt(article_id=article.id, target="CROSSREF", **kw)
    db.add(attempt)
    await db.commit()
    return attempt


async def _reload(db, row):
    await db.refresh(row)
    return row


async def _events(db, type_):
    return (
        await db.scalars(select(DomainEvent).where(DomainEvent.type == type_))
    ).all()


# ── Sending and checking ──────────────────────────────────────────────────


async def test_a_deposit_is_registered(db_session, world, crossref):
    _, article = world
    fake = crossref(
        httpx.Response(200, text="<html>SUCCESS: your batch was received</html>"),
        httpx.Response(200, text=SUCCESS_LOG),
    )
    attempt = await _attempt(db_session, article)
    assert await deposits.send(db_session, attempt.id) == "poll"
    await _reload(db_session, attempt)
    assert attempt.status == "SUBMITTED"
    assert attempt.doi == "10.5555/eco.1"
    assert attempt.remote_id == attempt.request_summary["file_name"]
    assert attempt.request_summary["schema_version"] == "5.4.0"

    post = fake.requests[0]
    assert str(post.url) == "https://test.crossref.org/servlet/deposit"
    body = post.content
    assert b'name="operation"\r\n\r\ndoMDUpload' in body
    assert b'name="login_id"\r\n\r\necop' in body
    assert b"<doi>10.5555/eco.1</doi>" in body
    # The password goes to Crossref and nowhere else
    stored = str(attempt.request_summary) + (attempt.response_log or "")
    assert PASSWORD not in stored

    assert await deposits.check(db_session, attempt.id) == "done"
    await _reload(db_session, attempt)
    assert attempt.status == "REGISTERED" and attempt.finished_at is not None
    assert "file_name=" in str(fake.requests[1].url)
    await db_session.refresh(article)
    assert article.doi == "10.5555/eco.1"
    assert article.doi_registered_at is not None
    assert len(await _events(db_session, deposit_events.DEPOSIT_SUCCEEDED)) == 1


async def test_polling_until_crossref_has_processed_the_file(
    db_session, world, crossref
):
    _, article = world
    crossref(httpx.Response(200, text=QUEUED_LOG))
    attempt = await _attempt(
        db_session, article, status="SUBMITTED", remote_id="eco-1.xml", doi="10.5555/x"
    )
    assert await deposits.check(db_session, attempt.id) == "poll"
    assert (await _reload(db_session, attempt)).status == "SUBMITTED"


async def test_a_record_crossref_rejects_is_failed_with_its_words(
    db_session, world, crossref
):
    _, article = world
    crossref(httpx.Response(200, text=FAILURE_LOG))
    attempt = await _attempt(
        db_session, article, status="SUBMITTED", remote_id="eco-1.xml", doi="10.5555/x"
    )
    assert await deposits.check(db_session, attempt.id) == "done"
    await _reload(db_session, attempt)
    assert attempt.status == "FAILED"
    assert attempt.messages == [
        "Record not processed because submitted version is older"
    ]
    assert attempt.response_log == FAILURE_LOG  # verbatim
    assert len(await _events(db_session, deposit_events.DEPOSIT_FAILED)) == 1


async def test_preflight_problems_stop_the_deposit(db_session, world, crossref):
    journal, article = world
    fake = crossref()
    journal.issn_online = None
    await db_session.commit()
    attempt = await _attempt(db_session, article)
    assert await deposits.send(db_session, attempt.id) == "done"
    await _reload(db_session, attempt)
    assert attempt.status == "FAILED"
    assert len(attempt.messages) == 1 and "no ISSN" in attempt.messages[0]
    assert fake.requests == []
    await db_session.refresh(article)
    assert article.doi is None  # nothing assigned for a deposit that never went


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(401, text="Login failed: bad credentials"),
        httpx.Response(200, text="<html>FAILURE: the file could not be read</html>"),
    ],
)
async def test_crossref_refusals_are_stored_verbatim_not_retried(
    db_session, world, crossref, answer
):
    _, article = world
    crossref(answer)
    attempt = await _attempt(db_session, article)
    assert await deposits.send(db_session, attempt.id) == "done"
    await _reload(db_session, attempt)
    assert attempt.status == "FAILED"
    assert answer.text in attempt.messages[0]
    assert answer.text in attempt.response_log


async def test_a_network_error_propagates_and_changes_nothing(
    db_session, world, crossref
):
    _, article = world
    crossref(httpx.ConnectTimeout("timed out"))
    attempt = await _attempt(db_session, article)
    with pytest.raises(httpx.ConnectTimeout):
        await deposits.send(db_session, attempt.id)
    await db_session.rollback()  # the worker's session closes the same way
    assert (await _reload(db_session, attempt)).status == "PENDING"
    await db_session.refresh(article)
    assert article.doi is None


async def test_with_the_flag_off_nothing_is_sent(
    db_session, world, crossref, monkeypatch
):
    _, article = world
    fake = crossref()
    monkeypatch.setattr(settings, "feature_doi_registration", False)
    attempt = await _attempt(db_session, article)
    assert await deposits.send(db_session, attempt.id) == "done"
    assert (await _reload(db_session, attempt)).status == "FAILED"
    assert fake.requests == []


async def test_a_duplicate_task_does_nothing(db_session, world, crossref):
    _, article = world
    fake = crossref()
    attempt = await _attempt(db_session, article, status="SUBMITTED", remote_id="x")
    assert await deposits.send(db_session, attempt.id) == "done"
    assert fake.requests == []


async def test_a_manual_deposit_queues_after_commit(db_session, world, sent):
    _, article = world
    attempt = await deposits.request(db_session, article.id)
    assert attempt.status == "PENDING" and attempt.event_id is None
    assert sent == [(str(attempt.id),)]


# ── The event handler ─────────────────────────────────────────────────────


@pytest.fixture
def sync_db():
    engine = create_engine(os.environ["DATABASE_URL_SYNC"])
    with Session(engine) as db:
        yield db
    engine.dispose()


async def _event(db, article, type_=ARTICLE_PUBLISHED):
    payload = {"article_id": article.id}
    if type_ == ARTICLE_UPDATED:
        payload["fields"] = ["title"]
    event = emit(
        db, type_, actor=Actor.system(), journal_id=article.journal_id, payload=payload
    )
    await db.commit()
    return event.id


def _handle(sync_db, event_id):
    deposit_events.start_crossref_deposit(sync_db, sync_db.get(DomainEvent, event_id))
    sync_db.commit()


def _attempts(sync_db):
    return sync_db.scalars(select(DepositAttempt)).all()


@pytest.fixture
def no_outbox_delivery(monkeypatch):
    from app.workers import event_tasks

    monkeypatch.setattr(event_tasks.deliver_event, "apply_async", lambda *a, **k: None)


async def test_the_handler_is_idempotent(
    db_session, world, sync_db, sent, no_outbox_delivery
):
    _, article = world
    event_id = await _event(db_session, article)
    _handle(sync_db, event_id)
    _handle(sync_db, event_id)  # delivered twice
    [attempt] = _attempts(sync_db)
    assert attempt.event_id == event_id and attempt.status == "PENDING"
    assert sent == [(str(attempt.id),)]


async def test_an_update_while_pending_is_covered_by_that_deposit(
    db_session, world, sync_db, sent, no_outbox_delivery
):
    _, article = world
    _handle(sync_db, await _event(db_session, article))
    _handle(sync_db, await _event(db_session, article, ARTICLE_UPDATED))
    assert len(_attempts(sync_db)) == 1
    # Once it was sent, an update makes a new deposit
    sync_db.execute(update(DepositAttempt).values(status="SUBMITTED"))
    sync_db.commit()
    _handle(sync_db, await _event(db_session, article, ARTICLE_UPDATED))
    assert len(_attempts(sync_db)) == 2


@pytest.mark.parametrize("case", ["flag_off", "auto_off", "imported", "withdrawn"])
async def test_the_handler_skips(
    db_session, world, sync_db, sent, no_outbox_delivery, monkeypatch, case
):
    journal, article = world
    if case == "flag_off":
        monkeypatch.setattr(settings, "feature_doi_registration", False)
    elif case == "auto_off":
        row = await db_session.get(JournalIndexingSettings, journal.id)
        row.crossref_auto_deposit = False
    elif case == "imported":
        article.source = "OJS_IMPORT"
    else:
        article.status, article.withdrawn_at = "WITHDRAWN", WHEN
        article.withdrawn_reason = "Duplicate"
    await db_session.commit()
    _handle(sync_db, await _event(db_session, article))
    assert _attempts(sync_db) == [] and sent == []


# ── The Celery wrappers ───────────────────────────────────────────────────


@pytest.fixture
def polls(monkeypatch):
    queued = []
    monkeypatch.setattr(
        indexing_tasks.crossref_poll,
        "apply_async",
        lambda args, countdown: queued.append((args, countdown)),
    )
    return queued


def test_a_timeout_retries_with_backoff_then_succeeds(monkeypatch, polls):
    outcomes = [httpx.ConnectTimeout("slow"), "poll"]

    def fake_run(fn, *args):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(indexing_tasks, "_run", fake_run)
    task = indexing_tasks.crossref_deposit
    with pytest.raises(Retry) as retry:
        task.apply(args=[str(uuid.uuid4())], throw=True)
    assert retry.value.when == indexing_tasks.SEND_RETRIES[0]
    task.apply(args=[A1], throw=True)  # the retry
    assert polls == [([A1, 0], indexing_tasks.POLLS[0])]


def test_after_the_last_retry_the_attempt_is_failed(monkeypatch):
    calls = []

    def fake_run(fn, *args):
        calls.append(fn.__name__)
        if fn.__name__ == "send":
            raise httpx.ConnectError("down")

    monkeypatch.setattr(indexing_tasks, "_run", fake_run)
    task = indexing_tasks.crossref_deposit
    request = {"retries": len(indexing_tasks.SEND_RETRIES)}
    task.apply(args=[A1], throw=True, **request)
    assert calls == ["send", "fail"]


def test_polling_stops_after_the_last_poll(monkeypatch, polls):
    monkeypatch.setattr(indexing_tasks, "_run", lambda fn, *a: "poll")
    indexing_tasks.crossref_poll.run(A1, 0)
    assert polls == [([A1, 1], indexing_tasks.POLLS[1])]
    polls.clear()
    indexing_tasks.crossref_poll.run(A1, len(indexing_tasks.POLLS) - 1)
    assert polls == []  # left SUBMITTED for the daily recheck


async def test_the_daily_recheck_finds_attempts_stuck_a_day(db_session, world):
    _, article = world
    old = await _attempt(
        db_session,
        article,
        status="SUBMITTED",
        submitted_at=datetime.now(UTC) - timedelta(days=2),
    )
    await _attempt(
        db_session, article, status="SUBMITTED", submitted_at=datetime.now(UTC)
    )
    await _attempt(
        db_session,
        article,
        status="REGISTERED",
        submitted_at=datetime.now(UTC) - timedelta(days=3),
    )
    assert await indexing_tasks._stuck(db_session) == [str(old.id)]


def test_tasks_run_on_the_indexing_queue():
    from app.workers.celery_app import celery_app

    route = celery_app.conf.task_routes["app.workers.indexing_tasks.*"]
    assert route == {"queue": "indexing"}
    beat = celery_app.conf.beat_schedule["indexing-recheck-submitted"]
    assert beat["task"] == "app.workers.indexing_tasks.recheck_submitted"


# ── Attempts that never reached the worker ────────────────────────────────


async def test_a_broker_error_after_commit_is_logged_not_raised(
    db_session, world, monkeypatch
):
    def down(args):
        raise ConnectionError("Redis is restarting")

    monkeypatch.setattr(queue_tasks.send_queued, "apply_async", down)
    _, article = world
    attempt = await deposits.request(db_session, article.id)
    assert (await _reload(db_session, attempt)).status == "PENDING"


async def test_the_daily_recheck_finds_attempts_never_sent(db_session, world):
    _, article = world
    two_days_ago = datetime.now(UTC) - timedelta(days=2)
    old = await _attempt(db_session, article, created_at=two_days_ago)
    old_doaj = DepositAttempt(
        article_id=article.id, target="DOAJ", created_at=two_days_ago
    )
    db_session.add(old_doaj)
    await db_session.commit()
    await _attempt(db_session, article)  # may still be in its retries
    await _attempt(db_session, article, status="FAILED", created_at=two_days_ago)
    assert sorted(await indexing_tasks._unsent(db_session)) == sorted(
        [(str(old.id), "CROSSREF"), (str(old_doaj.id), "DOAJ")]
    )


def test_the_daily_recheck_resends_them(monkeypatch):
    found = {"_stuck": [], "_unsent": [("a", "CROSSREF"), ("b", "DOAJ")]}
    monkeypatch.setattr(indexing_tasks, "_run", lambda fn, *a: found[fn.__name__])
    sent = []
    monkeypatch.setattr(
        indexing_tasks.crossref_deposit, "delay", lambda i: sent.append(("c", i))
    )
    monkeypatch.setattr(
        indexing_tasks.doaj_push, "delay", lambda i: sent.append(("d", i))
    )
    assert indexing_tasks.recheck_submitted() == 2
    assert sent == [("c", "a"), ("d", "b")]


def test_the_log_is_parsed_without_entities():
    """A normal log still reads; one carrying a DTD entity reads as "not yet"
    instead of being expanded (defusedxml, security review notes)."""
    assert client.parse_result(SUCCESS_LOG).registered is True
    evil = SUCCESS_LOG.replace(
        "<doi_batch_diagnostic",
        '<!DOCTYPE d [<!ENTITY x "boom">]>\n<doi_batch_diagnostic',
    ).replace("Successfully added", "&x;")
    result = client.parse_result(evil)
    assert result.done is False
    assert result.log == evil
