"""
In-app notifications API, admin test email and CLI (SPEC-notifications R5,
task B8). Real router, service and database (create_all); only the current
user is swapped and Celery is faked.
"""
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.cli import send_test_email as cli
from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models import EmailStatus, JournalMembership, Notification, RoleEnum, User
from app.workers import notification_tasks


class World:
    def __init__(self, db):
        self.db = db
        self.current: User | None = None

    async def user(self, email, admin=False):
        user = User(email=email, hashed_password="x", full_name=email.split("@")[0])
        self.db.add(user)
        await self.db.flush()
        if admin:
            self.db.add(
                JournalMembership(user_id=user.id, journal_id=None, role=RoleEnum.SUPER_ADMIN)
            )
        await self.db.commit()
        return user

    async def note(self, user, subject="S", created_at=None, read=False):
        n = Notification(
            user_id=user.id,
            recipient_email=user.email,
            type="system.test_email",
            subject=subject,
            body_text="B",
            link_path="/dashboard",
            email_status=EmailStatus.SKIPPED,
            read_at=datetime.now(UTC) if read else None,
        )
        if created_at:
            n.created_at = created_at
        self.db.add(n)
        await self.db.commit()
        return n


@pytest.fixture
async def world(db_session):
    return World(db_session)


@pytest.fixture
async def client(world, db_session):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: world.current
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.fixture
def queued(monkeypatch):
    calls = []
    monkeypatch.setattr(
        notification_tasks.send_notification_email,
        "apply_async",
        lambda args=None, kwargs=None, **o: calls.append(args),
    )
    return calls


# ── List, count, read ─────────────────────────────────────────────────────


async def test_list_shows_only_own_newest_first(client, world):
    me = await world.user("me@example.org")
    other = await world.user("other@example.org")
    t = datetime.now(UTC)
    await world.note(me, "old", created_at=t - timedelta(hours=2))
    await world.note(me, "new", created_at=t - timedelta(hours=1))
    await world.note(other, "theirs")
    world.current = me

    r = await client.get("/notifications")
    assert r.status_code == 200
    body = r.json()
    assert [n["subject"] for n in body] == ["new", "old"]
    assert set(body[0]) == {
        "id", "type", "subject", "body_text", "link_path", "journal_id", "read_at", "created_at",
    }


async def test_cursor_pagination_covers_equal_timestamps(client, world):
    me = await world.user("me@example.org")
    same = datetime.now(UTC)
    ids = {str((await world.note(me, f"n{i}", created_at=same)).id) for i in range(5)}
    world.current = me

    seen, before = [], None
    while True:
        params = {"limit": 2} | ({"before": before} if before else {})
        page = (await client.get("/notifications", params=params)).json()
        seen += [n["id"] for n in page]
        if len(page) < 2:
            break
        before = page[-1]["id"]
    assert len(seen) == 5 and set(seen) == ids


async def test_unknown_or_foreign_cursor_is_404(client, world):
    me = await world.user("me@example.org")
    other = await world.user("other@example.org")
    theirs = await world.note(other)
    world.current = me
    for cursor in (theirs.id, uuid.uuid4()):
        r = await client.get("/notifications", params={"before": str(cursor)})
        assert r.status_code == 404


@pytest.mark.parametrize("limit", [0, 51])
async def test_limit_bounds(client, world, limit):
    world.current = await world.user("me@example.org")
    r = await client.get("/notifications", params={"limit": limit})
    assert r.status_code == 422


async def test_unread_only_and_count(client, world):
    me = await world.user("me@example.org")
    await world.note(me, "read", read=True)
    await world.note(me, "unread")
    await world.note(await world.user("other@example.org"), "theirs")
    world.current = me

    unread = (await client.get("/notifications", params={"unread_only": True})).json()
    assert [n["subject"] for n in unread] == ["unread"]
    assert (await client.get("/notifications/unread-count")).json() == {"count": 1}


async def test_mark_read(client, world, db_session):
    me = await world.user("me@example.org")
    n = await world.note(me)
    world.current = me

    r = await client.post(f"/notifications/{n.id}/read")
    assert r.status_code == 204
    await db_session.refresh(n)
    first = n.read_at
    assert first is not None

    # Marking again keeps the original time.
    assert (await client.post(f"/notifications/{n.id}/read")).status_code == 204
    await db_session.refresh(n)
    assert n.read_at == first


async def test_mark_read_on_someone_elses_or_unknown_id_is_404(client, world, db_session):
    other = await world.user("other@example.org")
    theirs = await world.note(other)
    world.current = await world.user("me@example.org")

    for nid in (theirs.id, uuid.uuid4()):
        assert (await client.post(f"/notifications/{nid}/read")).status_code == 404
    await db_session.refresh(theirs)
    assert theirs.read_at is None


async def test_read_all_only_touches_own(client, world, db_session):
    me = await world.user("me@example.org")
    other = await world.user("other@example.org")
    mine = [await world.note(me), await world.note(me)]
    theirs = await world.note(other)
    world.current = me

    assert (await client.post("/notifications/read-all")).status_code == 204
    assert (await client.get("/notifications/unread-count")).json() == {"count": 0}
    for n in [*mine, theirs]:
        await db_session.refresh(n)
    assert all(n.read_at for n in mine)
    assert theirs.read_at is None


# ── Admin test email ──────────────────────────────────────────────────────


async def test_test_email_is_super_admin_only(client, world, queued):
    world.current = await world.user("me@example.org")
    assert (await client.post("/admin/notifications/test-email")).status_code == 403


async def test_test_email_sends_to_the_caller(client, world, queued, monkeypatch, db_session):
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.org")
    admin = await world.user("admin@example.org", admin=True)
    world.current = admin

    r = await client.post("/admin/notifications/test-email")
    assert r.status_code == 200
    body = r.json()
    assert body["email_status"] == "PENDING"
    row = await db_session.get(Notification, uuid.UUID(body["notification_id"]))
    assert row.user_id == admin.id and row.type == "system.test_email"
    # Queued once the endpoint committed.
    assert [args[0] for args in queued] == [body["notification_id"]]
    assert queued[0][1]["to"] == "admin@example.org"


async def test_test_email_skipped_when_smtp_off(client, world, queued, monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "")
    world.current = await world.user("admin@example.org", admin=True)
    body = (await client.post("/admin/notifications/test-email")).json()
    assert body["email_status"] == "SKIPPED"
    assert queued == []


async def test_test_email_rate_limited(client, world, queued, monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "")
    world.current = await world.user("admin@example.org", admin=True)
    codes = [(await client.post("/admin/notifications/test-email")).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]


async def test_admin_reads_delivery_status(client, world, db_session):
    world.current = await world.user("admin@example.org", admin=True)
    n = await world.note(world.current)
    n.email_status = EmailStatus.FAILED
    n.email_last_error = "SMTPRecipientsRefused: 550 no such user"
    await db_session.commit()

    r = await client.get(f"/admin/notifications/{n.id}")
    assert r.json() == {
        "notification_id": str(n.id),
        "email_status": "FAILED",
        "email_last_error": "SMTPRecipientsRefused: 550 no such user",
    }
    assert (await client.get(f"/admin/notifications/{uuid.uuid4()}")).status_code == 404


async def test_delivery_status_is_super_admin_only(client, world):
    me = await world.user("me@example.org")
    n = await world.note(me)
    world.current = me
    assert (await client.get(f"/admin/notifications/{n.id}")).status_code == 403


# ── CLI ───────────────────────────────────────────────────────────────────


@pytest.fixture
def sessions(db_session):
    return async_sessionmaker(db_session.bind, expire_on_commit=False)


async def test_cli_waits_for_the_worker_and_reports_sent(sessions, monkeypatch):
    """The fake queue runs the real task with a fake mailer, like a worker."""
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.org")
    monkeypatch.setattr(notification_tasks, "send_email", lambda email, cfg: "<id>")
    task = notification_tasks.send_notification_email
    monkeypatch.setattr(task, "apply_async", lambda args=None, **o: task.run(*args))

    status, error = await cli.send_test_email(sessions, "someone@example.org", timeout=5)
    assert (status, error) == (EmailStatus.SENT, None)


async def test_cli_reports_skipped_without_waiting(sessions, queued, monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "")
    status, _ = await cli.send_test_email(sessions, "someone@example.org", timeout=5)
    assert status == EmailStatus.SKIPPED
    assert queued == []


async def test_cli_gives_up_while_pending(sessions, queued, monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.org")
    status, _ = await cli.send_test_email(sessions, "someone@example.org", timeout=0.3)
    assert status == EmailStatus.PENDING
    assert len(queued) == 1


async def test_cli_uses_a_registered_users_name(sessions, world, queued, monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.org")
    await world.user("ada@example.org")
    await cli.send_test_email(sessions, "ada@example.org", timeout=0.1)
    assert "Hello ada," in queued[0][1]["text"]


@pytest.mark.parametrize(
    "status, error, code, text",
    [
        (EmailStatus.SENT, None, 0, "SENT"),
        (EmailStatus.SKIPPED, None, 1, "SKIPPED"),
        (EmailStatus.FAILED, "SMTPDataError: 554 no", 1, "FAILED: SMTPDataError: 554 no"),
        (EmailStatus.PENDING, None, 1, "make dev-worker"),
    ],
)
def test_cli_main_prints_status(monkeypatch, capsys, status, error, code, text):
    async def fake_run(email, timeout):
        return status, error

    monkeypatch.setattr(cli, "_run", fake_run)
    assert cli.main(["x@example.org"]) == code
    assert text in capsys.readouterr().out


async def test_db_rows_unchanged_by_list(client, world, db_session):
    """GET never marks anything read."""
    me = await world.user("me@example.org")
    await world.note(me)
    world.current = me
    await client.get("/notifications")
    rows = (await db_session.execute(select(Notification))).scalars().all()
    assert all(r.read_at is None for r in rows)
