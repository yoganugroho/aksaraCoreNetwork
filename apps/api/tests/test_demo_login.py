"""
One-click demo sign-in (docs/design/demo-mode.md §5.2; tasks/demo-mode DM2):
the status endpoint, the flag gate, each role's login, and a role switch
ending the previous session. Real routers and database (create_all); Redis is
faked.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_redis
from app.core.security import hash_password
from app.demo.accounts import ACCOUNTS, DEMO_JOURNAL_ID, is_demo_email
from app.main import create_app
from app.models import JournalMembership, User
from app.models.journal_membership import RoleEnum


class FakeRedis:
    def __init__(self):
        self.store = {}

    async def get(self, key):
        return self.store.get(key)

    async def setex(self, key, ttl, value):
        self.store[key] = value

    async def set(self, key, value, ex=None, nx=False):
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True


@pytest.fixture
def redis():
    return FakeRedis()


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "feature_demo_mode", True)


@pytest.fixture
async def ac(db_session, redis):
    app = create_app()

    async def _db():
        yield db_session
        await db_session.commit()

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_redis] = lambda: redis
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest.fixture
async def seeded(db_session):
    """The three demo users, as seed_demo will create them (no journal yet)."""
    for a in ACCOUNTS.values():
        db_session.add(
            User(
                id=a.user_id,
                email=a.email,
                hashed_password=hash_password("unguessable-in-real-seeding"),
                full_name=a.full_name,
                is_verified=True,
            )
        )
    await db_session.flush()
    db_session.add(
        JournalMembership(
            user_id=ACCOUNTS["admin"].user_id,
            journal_id=None,
            role=RoleEnum.SUPER_ADMIN,
        )
    )
    await db_session.commit()


async def _login(ac, role, cookies=None):
    ac.cookies.clear()
    return await ac.post("/auth/demo/login", json={"role": role}, cookies=cookies)


async def _me(ac, access):
    ac.cookies.clear()
    return await ac.get("/auth/me", cookies={"access_token": access})


# ── The flag ──────────────────────────────────────────────────────────────


async def test_off_status_says_so_and_login_is_404(ac, seeded):
    assert settings.feature_demo_mode is False
    assert (await ac.get("/auth/demo")).json() == {
        "enabled": False,
        "sample_journal_short_name": None,
        "resets_daily": False,
        "accounts": [],
    }
    assert (await _login(ac, "admin")).status_code == 404


async def test_on_status_lists_the_accounts_without_secrets(ac, enabled, monkeypatch):
    monkeypatch.setattr(settings, "demo_auto_reset", True)
    body = (await ac.get("/auth/demo")).json()
    assert body["enabled"] is True
    assert body["sample_journal_short_name"] == "jos"
    assert body["resets_daily"] is True
    assert [a["role"] for a in body["accounts"]] == ["admin", "journal_manager", "user"]
    assert body["accounts"][1]["landing_path"] == (
        f"/dashboard/journals/{DEMO_JOURNAL_ID}/queue"
    )
    for account in body["accounts"]:
        assert set(account) == {"role", "label", "email", "landing_path"}


async def test_resets_daily_follows_the_setting(ac, enabled):
    assert (await ac.get("/auth/demo")).json()["resets_daily"] is False


# ── Login ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("role", ["admin", "journal_manager", "user"])
async def test_each_role_signs_in(ac, enabled, seeded, role):
    r = await _login(ac, role)

    assert r.status_code == 200, r.text
    assert r.json() == {"role": role, "landing_path": ACCOUNTS[role].landing_path}
    set_cookie = " ".join(r.headers.get_list("set-cookie")).lower()
    assert "access_token=" in set_cookie and "refresh_token=" in set_cookie
    assert "httponly" in set_cookie
    me = await _me(ac, r.cookies["access_token"])
    assert me.json()["email"] == ACCOUNTS[role].email


async def test_admin_is_a_platform_admin(ac, enabled, seeded):
    r = await _login(ac, "admin")
    assert "SUPER_ADMIN" in (await _me(ac, r.cookies["access_token"])).json()["roles"]


async def test_an_unknown_role_is_422(ac, enabled, seeded):
    assert (await _login(ac, "SUPER_ADMIN")).status_code == 422


async def test_unseeded_is_503(ac, enabled, db_session):
    r = await _login(ac, "user")
    assert r.status_code == 503
    assert r.json()["detail"]["type"].endswith("/errors/demo-not-seeded")


async def test_an_inactive_demo_account_is_503(ac, enabled, seeded, db_session):
    user = await db_session.get(User, ACCOUNTS["user"].user_id)
    user.is_active = False
    await db_session.commit()
    assert (await _login(ac, "user")).status_code == 503


async def test_switching_roles_ends_the_previous_session(ac, enabled, seeded, redis):
    first = await _login(ac, "admin")
    old_access = first.cookies["access_token"]
    old_refresh = first.cookies["refresh_token"]

    second = await _login(
        ac,
        "user",
        cookies={"access_token": old_access, "refresh_token": old_refresh},
    )

    assert second.status_code == 200
    assert (await _me(ac, old_access)).status_code == 401
    assert f"blacklist:refresh:{old_refresh}" in redis.store
    me = await _me(ac, second.cookies["access_token"])
    assert me.json()["email"] == ACCOUNTS["user"].email


async def test_login_is_rate_limited(ac, enabled, seeded):
    codes = [(await _login(ac, "user")).status_code for _ in range(21)]
    assert codes == [200] * 20 + [429]


def test_is_demo_email():
    assert is_demo_email("Admin@Demo.Aksara.Science")
    assert not is_demo_email("admin@aksara.science")
