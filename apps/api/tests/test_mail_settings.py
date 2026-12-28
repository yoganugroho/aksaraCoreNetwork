"""
SMTP settings saved under Settings (they replace the SMTP_* env values).
DB-backed; nothing is sent.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.secrets import decrypt_secret
from app.main import create_app
from app.models import EmailStatus, MailSettings, Notification, User
from app.models.journal_membership import JournalMembership, RoleEnum
from app.notifications.types import NotificationType
from app.services.notification_service import notify
from app.workers import notification_tasks

URL = "/admin/mail-settings"
BODY = {
    "host": "smtp.example.org",
    "port": 465,
    "security": "ssl",
    "username": "info@example.org",
    "password": "s3cret-pass",
    "mail_from": "info@example.org",
    "mail_from_name": "Example Press",
}


@pytest.fixture
async def people(db_session, monkeypatch):
    # No SMTP in the environment, whatever the developer's .env says
    monkeypatch.setattr(settings, "smtp_host", "")
    admin = User(email="admin@example.org", hashed_password="x", full_name="Admin")
    other = User(email="other@example.org", hashed_password="x", full_name="Other")
    db_session.add_all([admin, other])
    await db_session.flush()
    db_session.add(
        JournalMembership(user_id=admin.id, journal_id=None, role=RoleEnum.SUPER_ADMIN)
    )
    await db_session.commit()
    return {"admin": admin, "other": other, "current": admin}


@pytest.fixture
async def client(people, db_session):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: people["current"]
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _row(db) -> MailSettings | None:
    db.expire_all()
    return await db.get(MailSettings, 1)


# ----- who may -----


@pytest.mark.parametrize("method", ["get", "put", "delete"])
async def test_only_a_super_admin(client, people, method):
    people["current"] = people["other"]
    kwargs = {"json": BODY} if method == "put" else {}
    res = await getattr(client, method)(URL, **kwargs)
    assert res.status_code == 403


# ----- saving -----


async def test_password_is_stored_encrypted_and_never_returned(client, db_session):
    res = await client.put(URL, json=BODY)
    assert res.status_code == 200, res.text
    for response in (res, await client.get(URL)):
        assert "s3cret-pass" not in response.text
        data = response.json()
        assert data["source"] == "SETTINGS"
        assert data["password_set"] is True
        assert data["host"] == "smtp.example.org"
    row = await _row(db_session)
    assert "s3cret-pass" not in row.password_encrypted
    assert decrypt_secret(row.password_encrypted) == "s3cret-pass"


async def test_blank_password_keeps_the_stored_one(client, db_session):
    await client.put(URL, json=BODY)
    res = await client.put(URL, json=BODY | {"password": "", "mail_from_name": "New"})
    assert res.status_code == 200, res.text
    row = await _row(db_session)
    assert row.mail_from_name == "New"
    assert decrypt_secret(row.password_encrypted) == "s3cret-pass"


@pytest.mark.parametrize(
    "change", [{"host": "smtp.attacker.example"}, {"username": "else@example.org"}]
)
async def test_stored_password_is_never_sent_somewhere_new(client, db_session, change):
    await client.put(URL, json=BODY)
    res = await client.put(URL, json=BODY | change | {"password": ""})
    assert res.status_code == 422, res.text
    assert (await _row(db_session)).host == "smtp.example.org"


async def test_env_password_is_not_copied_into_the_form(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.org")
    monkeypatch.setattr(settings, "smtp_password", "env-pass")
    res = await client.put(URL, json=BODY | {"password": ""})
    assert res.status_code == 422, res.text
    assert await _row(db_session) is None


@pytest.mark.parametrize(
    "change",
    [
        {"port": 6379},
        {"host": "smtp.example.org/path"},
        {"host": ""},
        {"mail_from": "not-an-address"},
        {"mail_from_name": "A\r\nBcc: b@example.org"},
        {"security": "plain"},
    ],
)
async def test_bad_values_are_refused(client, db_session, change):
    res = await client.put(URL, json=BODY | change)
    assert res.status_code == 422, res.text
    assert await _row(db_session) is None


@pytest.mark.parametrize("field", ["username", "password"])
async def test_sign_in_values_smtp_cannot_send_are_refused(client, db_session, field):
    """smtplib signs in with ASCII only: the send would crash, not fail."""
    res = await client.put(URL, json=BODY | {field: "kätzchen"})
    assert res.status_code == 422, res.text
    assert res.json()["detail"]["errors"][0]["field"] == field
    assert await _row(db_session) is None


async def test_pasted_spaces_are_dropped_but_not_from_the_password(client, db_session):
    blank = await client.put(URL, json=BODY | {"mail_from_name": "   "})
    assert blank.status_code == 422
    body = {"host": " smtp.example.org ", "username": " info@example.org ", "password": " p "}
    res = await client.put(URL, json=BODY | body)
    assert res.status_code == 200, res.text
    row = await _row(db_session)
    assert (row.host, row.username) == ("smtp.example.org", "info@example.org")
    assert decrypt_secret(row.password_encrypted) == " p "


async def test_unencrypted_smtp_needs_the_env_allowlist(client, monkeypatch):
    monkeypatch.setattr(settings, "debug", False)
    res = await client.put(URL, json=BODY | {"security": "none"})
    assert res.status_code == 422
    monkeypatch.setattr(settings, "smtp_insecure_allowlist", ["smtp.example.org"])
    res = await client.put(URL, json=BODY | {"security": "none"})
    assert res.status_code == 200, res.text


async def test_delete_goes_back_to_the_env(client, db_session, monkeypatch):
    await client.put(URL, json=BODY)
    monkeypatch.setattr(settings, "smtp_host", "env.example.org")
    res = await client.delete(URL)
    assert res.status_code == 200, res.text
    assert res.json()["source"] == "ENV"
    assert res.json()["host"] == "env.example.org"
    assert await _row(db_session) is None


async def test_demo_is_locked_and_ignores_a_stored_row(client, db_session, monkeypatch):
    await client.put(URL, json=BODY)
    monkeypatch.setattr(settings, "feature_demo_mode", True)
    assert (await client.put(URL, json=BODY)).status_code == 403
    assert (await client.delete(URL)).status_code == 403
    data = (await client.get(URL)).json()
    assert data["locked"] is True
    assert data["source"] == "NONE"


async def test_demo_visitors_do_not_see_the_env_values(client, monkeypatch):
    monkeypatch.setattr(settings, "feature_demo_mode", True)
    monkeypatch.setattr(settings, "smtp_host", "smtp.private.example")
    monkeypatch.setattr(settings, "smtp_username", "owner@private.example")
    monkeypatch.setattr(settings, "mail_from", "owner@private.example")
    res = await client.get(URL)
    assert res.json()["locked"] is True
    assert "private.example" not in res.text


# ----- sending -----


async def _notify_admin(db, people):
    n = await notify(
        db,
        type=NotificationType.SYSTEM_TEST_EMAIL,
        recipient=people["admin"],
        context={"name": "Admin"},
    )
    await db.commit()
    return n.id


@pytest.fixture
def mail(monkeypatch):
    sent = []
    monkeypatch.setattr(
        notification_tasks, "send_email", lambda email, cfg: sent.append((email, cfg))
    )
    return sent


EMAIL = {"to": "a@example.org", "subject": "S", "text": "T", "html": "<p>H</p>"}


async def test_saved_settings_turn_email_on_and_are_used_to_send(
    client, db_session, people, mail
):
    await client.put(URL, json=BODY)
    nid = await _notify_admin(db_session, people)
    row = await db_session.get(Notification, nid)
    assert row.email_status == EmailStatus.PENDING
    assert row.subject == "Test email from Example Press"

    notification_tasks.send_notification_email.run(str(nid), EMAIL)

    ((_, cfg),) = mail
    assert (cfg.host, cfg.port, cfg.security) == ("smtp.example.org", 465, "ssl")
    assert (cfg.username, cfg.password) == ("info@example.org", "s3cret-pass")
    assert cfg.mail_from_name == "Example Press"
    db_session.expire_all()
    assert (await db_session.get(Notification, nid)).email_status == EmailStatus.SENT


async def test_the_worker_ignores_a_stored_row_in_demo_mode(
    client, db_session, people, mail, monkeypatch
):
    await client.put(URL, json=BODY)
    nid = await _notify_admin(db_session, people)
    monkeypatch.setattr(settings, "feature_demo_mode", True)
    notification_tasks.send_notification_email.run(str(nid), EMAIL)
    assert mail == []
    db_session.expire_all()
    row = await db_session.get(Notification, nid)
    assert row.email_status == EmailStatus.SKIPPED


async def test_unreadable_stored_password_fails_the_email_not_the_action(
    client, db_session, people, mail
):
    await client.put(URL, json=BODY)
    (await _row(db_session)).password_encrypted = "not-a-token"
    await db_session.commit()
    await db_session.refresh(people["admin"])

    nid = await _notify_admin(db_session, people)  # must not raise
    notification_tasks.send_notification_email.run(str(nid), EMAIL)

    assert mail == []
    db_session.expire_all()
    row = await db_session.get(Notification, nid)
    assert row.email_status == EmailStatus.FAILED
    assert "password" in row.email_last_error.lower()
