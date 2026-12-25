"""
notify() with send-after-commit (SPEC-notifications R3/R7, task B5).
DB-backed (`make infra`); Celery is patched, nothing is queued for real.
"""
import uuid
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models import EmailStatus, Notification, User
from app.notifications.types import REGISTRY, NotificationType
from app.services.notification_service import notify
from app.workers import notification_tasks, queue_tasks

from .queued_tasks import send_at_once

TEST = NotificationType.SYSTEM_TEST_EMAIL
CTX = {"name": "Ada"}


@pytest.fixture
def queued(monkeypatch):
    """Record apply_async calls instead of talking to Redis."""
    calls = []

    def fake_apply_async(args=None, kwargs=None, **options):
        calls.append({"args": args, "kwargs": kwargs, **options})

    send_at_once(monkeypatch)
    monkeypatch.setattr(
        notification_tasks.send_notification_email, "apply_async", fake_apply_async
    )
    return calls


@pytest.fixture
def email_on(monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.org")


async def _user(db, email="ada@example.org"):
    user = User(email=email, hashed_password="x", full_name="Ada")
    db.add(user)
    await db.commit()
    return user


async def _rows(db):
    return (await db.execute(select(Notification))).scalars().all()


async def test_commit_queues_one_task_per_email(db_session, queued, email_on):
    user = await _user(db_session)
    first = await notify(db_session, type=TEST, recipient=user, context=CTX)
    second = await notify(db_session, type=TEST, recipient="other@example.org", context=CTX)
    assert queued == []  # nothing before commit

    await db_session.commit()

    assert [c["args"][0] for c in queued] == [str(first.id), str(second.id)]
    email = queued[0]["args"][1]
    assert email["to"] == "ada@example.org"
    assert email["subject"] == "Test email from Aksara Core Network"
    assert "Hello Ada" in email["text"] and "Hello Ada" in email["html"]
    # Logs and events show only the notification id.
    assert queued[0]["argsrepr"] == repr((str(first.id),))
    assert queued[0]["kwargsrepr"] == "{}"

    # A later commit on the same session doesn't queue them again.
    await db_session.commit()
    assert len(queued) == 2


async def test_rollback_queues_nothing_and_keeps_no_row(db_session, queued, email_on):
    user = await _user(db_session)
    await notify(db_session, type=TEST, recipient=user, context=CTX)
    await db_session.rollback()

    assert await _rows(db_session) == []
    # A later real commit must not send the rolled-back email.
    await _user(db_session, "later@example.org")
    assert queued == []


async def test_an_email_redis_refused_is_sent_by_the_sweep(
    db_session, queued, email_on, monkeypatch
):
    """It used to be lost: nothing tried again."""

    def refused(*a, **k):
        raise ConnectionError("redis is down")

    with monkeypatch.context() as down:
        down.setattr(queue_tasks.send_queued, "apply_async", refused)
        down.setattr(
            notification_tasks.send_notification_email, "apply_async", refused
        )
        n = await notify(
            db_session, type=TEST, recipient="ada@example.org", context=CTX
        )
        await db_session.commit()  # doesn't raise
    assert queued == []

    monkeypatch.setattr(queue_tasks, "SWEEP_AFTER", timedelta(0))
    queue_tasks.sweep_queued.run()
    assert [c["args"][0] for c in queued] == [str(n.id)]
    assert "Hello Ada" in queued[0]["args"][1]["text"]


async def test_row_contents(db_session, queued, email_on):
    user = await _user(db_session)
    n = await notify(
        db_session,
        type=TEST,
        recipient=user,
        context=CTX,
        link_path="/dashboard/settings",
    )
    await db_session.commit()

    (row,) = await _rows(db_session)
    assert row.id == n.id
    assert row.user_id == user.id
    assert row.recipient_email == "ada@example.org"
    assert row.type == "system.test_email"
    assert row.subject == "Test email from Aksara Core Network"
    assert "Hello Ada" in row.body_text
    assert row.link_path == "/dashboard/settings"
    assert row.email_status == EmailStatus.PENDING
    assert row.read_at is None


async def test_bare_email_of_known_user_links_the_account(db_session, queued, email_on):
    user = await _user(db_session)
    known = await notify(db_session, type=TEST, recipient="Ada@Example.org", context=CTX)
    unknown = await notify(db_session, type=TEST, recipient="nobody@example.org", context=CTX)
    assert known.user_id == user.id
    assert unknown.user_id is None
    assert unknown.recipient_email == "nobody@example.org"


async def test_email_disabled_stores_skipped_and_queues_nothing(
    db_session, queued, monkeypatch
):
    monkeypatch.setattr(settings, "smtp_host", "")
    user = await _user(db_session)
    n = await notify(db_session, type=TEST, recipient=user, context=CTX)
    await db_session.commit()
    assert n.email_status == EmailStatus.SKIPPED
    assert queued == []


async def test_in_app_only_type_is_skipped(db_session, queued, email_on, monkeypatch):
    monkeypatch.setitem(REGISTRY, TEST, replace(REGISTRY[TEST], sends_email=False))
    user = await _user(db_session)
    n = await notify(db_session, type=TEST, recipient=user, context=CTX)
    await db_session.commit()
    assert n.email_status == EmailStatus.SKIPPED
    assert queued == []


@pytest.mark.parametrize(
    "link_path",
    [
        "https://evil.example.org/x",
        "//evil.example.org/x",
        "/\\evil.example.org/x",
        "javascript:alert(1)",
        "dashboard/x",
        "",
    ],
)
async def test_unsafe_link_path_refused(db_session, queued, email_on, link_path):
    user = await _user(db_session)
    with pytest.raises(ValueError):
        await notify(db_session, type=TEST, recipient=user, context=CTX, link_path=link_path)


@pytest.mark.parametrize("recipient", ["not-an-email", "a@example.org\r\nBcc: b@example.org"])
async def test_invalid_recipient_refused(db_session, queued, email_on, recipient):
    with pytest.raises(ValueError):
        await notify(db_session, type=TEST, recipient=recipient, context=CTX)


async def test_stored_body_has_link_placeholder_sent_email_has_token(
    db_session, queued, email_on, monkeypatch
):
    # system.test_email has no token links yet, so declare `name` as one.
    monkeypatch.setitem(REGISTRY, TEST, replace(REGISTRY[TEST], link_keys=frozenset({"name"})))
    token_url = f"https://aksara.example.org/invite/{uuid.uuid4().hex}"
    user = await _user(db_session)

    await notify(db_session, type=TEST, recipient=user, context={"name": token_url})
    await db_session.commit()

    (row,) = await _rows(db_session)
    assert token_url not in row.body_text and token_url not in row.subject
    assert "[link]" in row.body_text
    sent = queued[0]["args"][1]
    assert token_url in sent["text"] and token_url in sent["html"]
    assert token_url not in queued[0]["argsrepr"]


async def test_template_error_fails_notify(db_session, queued, email_on):
    import jinja2

    user = await _user(db_session)
    with pytest.raises(jinja2.UndefinedError):
        await notify(db_session, type=TEST, recipient=user, context={})


# ── Delivery task (B6) ────────────────────────────────────────────────────

from celery.exceptions import Retry  # noqa: E402

from app.services.mailer import PermanentMailError, TemporaryMailError  # noqa: E402

EMAIL = {"to": "ada@example.org", "subject": "S", "text": "T", "html": "<p>H</p>"}


@pytest.fixture
def mail(monkeypatch):
    """Fake mailer: records sends; set `.error` to make it raise."""

    class Fake:
        sent: list = []
        error: Exception | None = None

    def fake_send(email, cfg):
        if Fake.error:
            raise Fake.error
        Fake.sent.append(email)
        return "<id@example.org>"

    Fake.sent = []
    monkeypatch.setattr(notification_tasks, "send_email", fake_send)
    return Fake


@pytest.fixture
def retries(monkeypatch):
    """Record self.retry() calls instead of re-queueing."""
    calls = []

    def fake_retry(**kwargs):
        calls.append(kwargs)
        return Retry()

    monkeypatch.setattr(notification_tasks.send_notification_email, "retry", fake_retry)
    return calls


def _run(notification_id, retries_so_far=0):
    task = notification_tasks.send_notification_email
    task.push_request(retries=retries_so_far)
    try:
        task.run(str(notification_id), EMAIL)
    finally:
        task.pop_request()


async def _pending(db, queued):
    user = await _user(db)
    n = await notify(db, type=TEST, recipient=user, context=CTX)
    await db.commit()
    return n.id


async def _reload(db, nid):
    db.expire_all()
    return await db.get(Notification, nid)


async def test_task_sends_and_marks_sent(db_session, queued, email_on, mail):
    nid = await _pending(db_session, queued)
    _run(nid)
    row = await _reload(db_session, nid)
    assert row.email_status == EmailStatus.SENT
    assert row.sent_at is not None
    assert row.email_attempts == 1
    (sent,) = mail.sent
    assert (sent.to, sent.subject, sent.text, sent.html) == ("ada@example.org", "S", "T", "<p>H</p>")


async def test_task_does_not_resend_a_sent_row(db_session, queued, email_on, mail):
    nid = await _pending(db_session, queued)
    _run(nid)
    _run(nid)
    assert len(mail.sent) == 1


async def test_task_ignores_missing_row(db_session, email_on, mail):
    _run(uuid.uuid4())
    assert mail.sent == []


async def test_task_skips_when_email_was_disabled(db_session, queued, email_on, mail, monkeypatch):
    nid = await _pending(db_session, queued)
    monkeypatch.setattr(settings, "smtp_host", "")
    _run(nid)
    assert (await _reload(db_session, nid)).email_status == EmailStatus.SKIPPED
    assert mail.sent == []


@pytest.mark.parametrize("attempt, countdown", [(0, 60), (1, 300), (2, 1500)])
async def test_temporary_error_retries_on_schedule(
    db_session, queued, email_on, mail, retries, attempt, countdown
):
    nid = await _pending(db_session, queued)
    mail.error = TemporaryMailError("SMTPServerDisconnected: gone")
    with pytest.raises(Retry):
        _run(nid, retries_so_far=attempt)

    (call,) = retries
    assert call["countdown"] == countdown
    # The retried message keeps hiding the email in logs.
    assert call["argsrepr"] == repr((str(nid),))
    assert call["kwargsrepr"] == "{}"
    row = await _reload(db_session, nid)
    assert row.email_status == EmailStatus.PENDING
    assert row.email_last_error == "SMTPServerDisconnected: gone"


async def test_temporary_error_after_last_retry_fails(
    db_session, queued, email_on, mail, retries, caplog, monkeypatch
):
    # alembic's fileConfig() in the migration tests disables existing loggers.
    monkeypatch.setattr(notification_tasks.logger, "disabled", False)
    nid = await _pending(db_session, queued)
    mail.error = TemporaryMailError("x" * 800)
    _run(nid, retries_so_far=3)

    assert retries == []
    row = await _reload(db_session, nid)
    assert row.email_status == EmailStatus.FAILED
    assert len(row.email_last_error) == 500
    assert str(nid) in caplog.text
    assert "x" * 20 not in caplog.text  # only the id and error type are logged


async def test_permanent_error_fails_at_once(db_session, queued, email_on, mail, retries):
    nid = await _pending(db_session, queued)
    mail.error = PermanentMailError("SMTPRecipientsRefused: 550 no such user")
    _run(nid)
    assert retries == []
    row = await _reload(db_session, nid)
    assert row.email_status == EmailStatus.FAILED
    assert row.email_last_error == "SMTPRecipientsRefused: 550 no such user"


def test_task_is_routed_to_notifications_queue():
    from app.workers.celery_app import celery_app

    route = celery_app.amqp.router.route({}, notification_tasks.send_notification_email.name)
    assert route["queue"].name == "notifications"
    assert "app.workers.notification_tasks" in celery_app.conf.include
