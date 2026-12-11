"""
ARN's address and journal connections (SPEC-pool-connector R1; task PC2),
against the fake ARN. Who may do what, that a key or secret never comes
back, that each journal's calls carry its own key (criterion 9), and test
and disconnect.
"""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.secrets import decrypt_secret
from app.main import create_app
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.pool import JournalPoolConnection, PoolSettings
from app.models.user import User
from app.pool_connector.client import ArnClient, ArnError

from .fake_arn import BASE_URL, FakeArn, wired

R = RoleEnum


class World:
    pass


@pytest.fixture
async def world(db_session, monkeypatch):
    monkeypatch.setattr(settings, "feature_reviewer_pool", True)
    w = World()

    def user(name):
        return User(email=f"{name}@example.org", hashed_password="x", full_name=name)

    w.manager, w.editor, w.other_manager, w.admin = (
        user("manager"),
        user("editor"),
        user("othermanager"),
        user("admin"),
    )
    w.journal = Journal(name="J", short_name="jj")
    w.other = Journal(name="Other", short_name="other")
    db_session.add_all(
        [w.manager, w.editor, w.other_manager, w.admin, w.journal, w.other]
    )
    await db_session.flush()
    db_session.add_all(
        [
            JournalMembership(
                user_id=w.manager.id, journal_id=w.journal.id, role=R.JOURNAL_MANAGER
            ),
            JournalMembership(
                user_id=w.editor.id, journal_id=w.journal.id, role=R.EDITOR_IN_CHIEF
            ),
            JournalMembership(
                user_id=w.other_manager.id,
                journal_id=w.other.id,
                role=R.JOURNAL_MANAGER,
            ),
            JournalMembership(user_id=w.admin.id, journal_id=None, role=R.SUPER_ADMIN),
            PoolSettings(id=1, arn_base_url=BASE_URL),
        ]
    )
    await db_session.commit()
    w.current = w.manager
    w.arn = FakeArn()
    # Two journals of two different ARN accounts
    w.arn_journal = w.arn.add_journal("account-a", "Jurnal Satu", "ID")
    w.arn_other = w.arn.add_journal("account-b", "Jurnal Dua", "MY")
    with wired(w.arn):
        yield w


@pytest.fixture
async def client(world, db_session):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: world.current
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


def keys(arn_journal) -> dict:
    return {"key": arn_journal.key, "webhook_secret": arn_journal.webhook_secret}


# ----- ARN's address -----


async def test_a_super_admin_sets_arns_address(client, world, db_session):
    world.current = world.admin
    response = await client.put(
        "/admin/pool/settings",
        json={"arn_base_url": "https://reviewer.aksara.science/api/v1/"},
    )
    assert response.json() == {"arn_base_url": "https://reviewer.aksara.science"}
    assert (await client.get("/admin/pool/settings")).json() == response.json()
    row = await db_session.get(PoolSettings, 1)
    await db_session.refresh(row)
    assert row.arn_base_url == "https://reviewer.aksara.science"


@pytest.mark.parametrize(
    "url",
    [
        "http://reviewer.aksara.science",
        "ftp://reviewer.aksara.science",
        "reviewer.aksara.science",
        "https://user:pw@reviewer.aksara.science",
        "https://reviewer.aksara.science?x=1",
    ],
)
async def test_a_bad_address_is_refused(client, world, url):
    world.current = world.admin
    response = await client.put("/admin/pool/settings", json={"arn_base_url": url})
    assert response.status_code == 422


async def test_http_only_to_this_machine(client, world):
    world.current = world.admin
    response = await client.put(
        "/admin/pool/settings", json={"arn_base_url": "http://localhost:8010"}
    )
    assert response.json() == {"arn_base_url": "http://localhost:8010"}


async def test_only_a_super_admin_sets_the_address(client, world):
    for who in (world.manager, world.editor):
        world.current = who
        assert (await client.get("/admin/pool/settings")).status_code == 403
        response = await client.put(
            "/admin/pool/settings", json={"arn_base_url": "https://x.example"}
        )
        assert response.status_code == 403


async def test_the_address_takes_no_key(client, world):
    world.current = world.admin
    response = await client.put(
        "/admin/pool/settings",
        json={"arn_base_url": "https://x.example", "key": "arnk_123456789012"},
    )
    assert response.status_code == 422


# ----- A journal's connection -----


async def test_connecting_stores_the_key_encrypted(client, world, db_session):
    response = await client.put(
        f"/journals/{world.journal.id}/pool", json=keys(world.arn_journal)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["connected"] is True
    assert body["key_last4"] == world.arn_journal.key[-4:]
    # Never the key or the secret, in any form
    for secret in (world.arn_journal.key, world.arn_journal.webhook_secret):
        assert secret not in response.text
        assert (
            secret not in (await client.get(f"/journals/{world.journal.id}/pool")).text
        )
    row = await db_session.get(JournalPoolConnection, world.journal.id)
    await db_session.refresh(row)
    assert world.arn_journal.key not in row.key_encrypted
    assert decrypt_secret(row.key_encrypted) == world.arn_journal.key
    assert (
        decrypt_secret(row.webhook_secret_encrypted) == world.arn_journal.webhook_secret
    )


@pytest.mark.parametrize(
    "body",
    [
        {"key": "sk-not-an-arn-key-1234", "webhook_secret": "whsec_abcdefghij"},
        {"key": "arnk_abcdefghij12", "webhook_secret": "not-a-secret-123"},
        {"key": "arnk_abcdefghij12"},
        {"key": "arnk_abcdefghij12", "webhook_secret": "whsec_abcdefghij", "x": 1},
    ],
)
async def test_a_bad_key_or_secret_is_refused(client, world, body):
    response = await client.put(f"/journals/{world.journal.id}/pool", json=body)
    assert response.status_code == 422


async def test_only_the_journals_manager_connects_it(client, world):
    path = f"/journals/{world.journal.id}/pool"
    for who in (world.editor, world.other_manager):
        world.current = who
        assert (await client.put(path, json=keys(world.arn_journal))).status_code == 403
        assert (await client.get(path)).status_code == 403
        assert (await client.post(f"{path}/test")).status_code == 403
        assert (await client.delete(path)).status_code == 403
    world.current = world.admin
    assert (await client.put(path, json=keys(world.arn_journal))).status_code == 200


async def test_testing_pings_arn_with_the_journals_key(client, world, db_session):
    await client.put(f"/journals/{world.journal.id}/pool", json=keys(world.arn_journal))
    response = await client.post(f"/journals/{world.journal.id}/pool/test")
    assert response.json() == {
        "ok": True,
        "journal_name": "Jurnal Satu",
        "journal_country": "ID",
    }
    [request] = world.arn.requests
    assert request.url == f"{BASE_URL}/api/v1/ping"
    assert request.headers["authorization"] == f"Bearer {world.arn_journal.key}"
    view = (await client.get(f"/journals/{world.journal.id}/pool")).json()
    assert view["last_success_at"] is not None


async def test_a_refused_key_is_the_managers_to_fix(client, world):
    await client.put(f"/journals/{world.journal.id}/pool", json=keys(world.arn_journal))
    world.arn.revoked.add(world.arn_journal.key)
    response = await client.post(f"/journals/{world.journal.id}/pool/test")
    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "key_revoked"
    assert "issue a new one" in response.json()["detail"]["message"]


async def test_testing_before_connecting(client, world, db_session):
    response = await client.post(f"/journals/{world.journal.id}/pool/test")
    assert (response.status_code, response.json()["detail"]["code"]) == (
        409,
        "not_connected",
    )
    await db_session.delete(await db_session.get(PoolSettings, 1))
    await db_session.commit()
    await client.put(f"/journals/{world.journal.id}/pool", json=keys(world.arn_journal))
    response = await client.post(f"/journals/{world.journal.id}/pool/test")
    assert response.json()["detail"]["code"] == "not_configured"
    assert world.arn.requests == []


async def test_disconnecting_forgets_the_key(client, world, db_session):
    path = f"/journals/{world.journal.id}/pool"
    await client.put(path, json=keys(world.arn_journal))
    assert (await client.delete(path)).status_code == 204
    assert (await client.get(path)).json() == {
        "connected": False,
        "key_last4": None,
        "last_success_at": None,
        "connected_at": None,
    }
    row = await db_session.get(JournalPoolConnection, world.journal.id)
    await db_session.refresh(row)
    assert (row.key_encrypted, row.webhook_secret_encrypted) == ("", "")
    with pytest.raises(ArnError) as error:
        await ArnClient.for_journal(db_session, world.journal.id)
    assert error.value.code == "not_connected"
    # Connecting again works, with a rotated key
    world.arn.revoked.add(world.arn_journal.key)
    fresh = world.arn.add_journal("account-a", "Jurnal Satu", "ID")
    assert (await client.put(path, json=keys(fresh))).json()["connected"] is True
    assert (await client.post(f"{path}/test")).status_code == 200


# ----- Criterion 9: each journal with its own key -----


async def test_each_journal_calls_arn_with_its_own_key(client, world, db_session):
    await client.put(f"/journals/{world.journal.id}/pool", json=keys(world.arn_journal))
    world.current = world.other_manager
    await client.put(f"/journals/{world.other.id}/pool", json=keys(world.arn_other))
    world.current = world.manager
    one = await client.post(f"/journals/{world.journal.id}/pool/test")
    world.current = world.other_manager
    two = await client.post(f"/journals/{world.other.id}/pool/test")
    assert (one.json()["journal_name"], two.json()["journal_name"]) == (
        "Jurnal Satu",
        "Jurnal Dua",
    )
    assert [r.headers["authorization"] for r in world.arn.requests] == [
        f"Bearer {world.arn_journal.key}",
        f"Bearer {world.arn_other.key}",
    ]
    for journal, arn_journal in (
        (world.journal, world.arn_journal),
        (world.other, world.arn_other),
    ):
        arn_client = await ArnClient.for_journal(db_session, journal.id)
        assert (await arn_client.ping())["journal_name"] == arn_journal.name


async def test_the_flag_off_hides_every_route(client, world, monkeypatch):
    monkeypatch.setattr(settings, "feature_reviewer_pool", False)
    world.current = world.admin
    for method, path in (
        ("GET", "/admin/pool/settings"),
        ("PUT", "/admin/pool/settings"),
        ("GET", f"/journals/{world.journal.id}/pool"),
        ("PUT", f"/journals/{world.journal.id}/pool"),
        ("POST", f"/journals/{world.journal.id}/pool/test"),
        ("DELETE", f"/journals/{world.journal.id}/pool"),
    ):
        assert (await client.request(method, path)).status_code == 404, path
    rows = (await client.get("/health")).status_code
    assert rows == 200


async def test_no_connection_rows_without_a_put(world, db_session):
    assert (await db_session.scalars(select(JournalPoolConnection))).all() == []
