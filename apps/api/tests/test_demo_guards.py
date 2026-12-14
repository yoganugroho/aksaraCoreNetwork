"""
Demo-mode guards (docs/design/demo-mode.md §5.3; tasks/demo-mode DM3): with
one-click admin, visitors can't delete or move the sample journal, remove a
demo account's staff role, save shared API keys, or register. The same calls
work on other targets, and with the flag off nothing changes.
"""

import pytest

from app.core.config import settings
from app.core.security import create_access_token
from app.demo.accounts import ACCOUNTS, DEMO_JOURNAL_ID
from app.models import JournalMembership, User
from app.models.journal import Journal
from app.models.journal_membership import RoleEnum

from . import test_demo_login as _dl

redis, ac, seeded = _dl.redis, _dl.ac, _dl.seeded

ADMIN, MANAGER, USER = (
    ACCOUNTS[r].user_id for r in ("admin", "journal_manager", "user")
)


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "feature_demo_mode", True)


@pytest.fixture
async def world(db_session, seeded):
    """The sample journal with the demo manager, and another journal with a
    non-demo manager."""
    demo = Journal(
        id=DEMO_JOURNAL_ID, name="Journal of Open Scholarship", short_name="jos"
    )
    other = Journal(name="Other Journal", short_name="other")
    stranger = User(email="stranger@example.org", hashed_password="x", full_name="S")
    db_session.add_all([demo, other, stranger])
    await db_session.flush()
    manager = JournalMembership(
        user_id=MANAGER, journal_id=demo.id, role=RoleEnum.JOURNAL_MANAGER
    )
    stranger_on_demo = JournalMembership(
        user_id=stranger.id, journal_id=demo.id, role=RoleEnum.ASSOCIATE_EDITOR
    )
    stranger_manages_other = JournalMembership(
        user_id=stranger.id, journal_id=other.id, role=RoleEnum.JOURNAL_MANAGER
    )
    db_session.add_all([manager, stranger_on_demo, stranger_manages_other])
    await db_session.commit()
    return {
        "other": other.id,
        "stranger": stranger.id,
        "manager_membership": manager.id,
        "stranger_on_demo": stranger_on_demo.id,
    }


def _as(user_id):
    return {"access_token": create_access_token(str(user_id))}


def _protected(r, slug="demo-protected"):
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["type"].endswith(f"/errors/{slug}")


# ── The sample journal ────────────────────────────────────────────────────


async def test_the_sample_journal_cant_be_deleted(ac, enabled, world):
    _protected(await ac.delete(f"/journals/{DEMO_JOURNAL_ID}", cookies=_as(ADMIN)))
    r = await ac.delete(f"/journals/{world['other']}", cookies=_as(ADMIN))
    assert r.status_code == 204, r.text


async def test_without_demo_mode_the_sample_journal_can_be_deleted(ac, world):
    r = await ac.delete(f"/journals/{DEMO_JOURNAL_ID}", cookies=_as(ADMIN))
    assert r.status_code == 204, r.text


@pytest.mark.parametrize(
    "change", [{"short_name": "gone"}, {"custom_domain": "journal.example.org"}]
)
async def test_the_sample_journal_cant_move(ac, enabled, world, change):
    url = f"/journals/{DEMO_JOURNAL_ID}/settings"
    _protected(await ac.patch(url, json=change, cookies=_as(MANAGER)))


async def test_other_settings_still_save(ac, enabled, world):
    url = f"/journals/{DEMO_JOURNAL_ID}/settings"
    # The settings form may send the unchanged short name along.
    body = {"name": "Renamed by a visitor", "short_name": "jos"}
    r = await ac.patch(url, json=body, cookies=_as(MANAGER))
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Renamed by a visitor"


async def test_other_journals_can_change_short_name(ac, enabled, world):
    url = f"/journals/{world['other']}/settings"
    r = await ac.patch(
        url, json={"short_name": "moved"}, cookies=_as(world["stranger"])
    )
    assert r.status_code == 200, r.text


# ── Staff ─────────────────────────────────────────────────────────────────


async def test_a_demo_account_cant_be_removed_from_staff(ac, enabled, world):
    url = f"/journals/{DEMO_JOURNAL_ID}/members/{world['manager_membership']}"
    _protected(await ac.delete(url, params={"force": "true"}, cookies=_as(ADMIN)))


async def test_other_staff_can_still_be_removed(ac, enabled, world):
    url = f"/journals/{DEMO_JOURNAL_ID}/members/{world['stranger_on_demo']}"
    r = await ac.delete(url, cookies=_as(MANAGER))
    assert r.status_code == 204, r.text


# ── Shared API keys ───────────────────────────────────────────────────────

KEY = {"provider": "openai", "api_key": "sk-test-0123456789abcdef"}


async def test_demo_accounts_cant_save_a_personal_key(ac, enabled, world):
    _protected(
        await ac.post("/ai-providers/", json=KEY, cookies=_as(USER)),
        "demo-byok-disabled",
    )
    r = await ac.post("/ai-providers/", json=KEY, cookies=_as(world["stranger"]))
    assert r.status_code == 201, r.text


async def test_the_sample_journal_cant_save_a_key(ac, enabled, world):
    url = f"/journals/{DEMO_JOURNAL_ID}/ai-providers"
    _protected(await ac.post(url, json=KEY, cookies=_as(MANAGER)), "demo-byok-disabled")
    other = f"/journals/{world['other']}/ai-providers"
    r = await ac.post(other, json=KEY, cookies=_as(world["stranger"]))
    assert r.status_code == 201, r.text


# ── The reviewer pool connection ──────────────────────────────────────────

POOL_KEY = {"key": "arnk_0123456789ab", "webhook_secret": "whsec_0123456789ab"}


@pytest.fixture
def pool(monkeypatch):
    monkeypatch.setattr(settings, "feature_reviewer_pool", True)


async def test_visitors_cant_change_the_pool_connection(ac, enabled, pool, world):
    """It comes from DEMO_ARN_*: no visitor can point ARN's address elsewhere,
    connect a journal with their own key, or disconnect the sample journal."""
    body = {"arn_base_url": "https://elsewhere.example.org"}
    _protected(await ac.put("/admin/pool/settings", json=body, cookies=_as(ADMIN)))
    for journal, user in (
        (DEMO_JOURNAL_ID, MANAGER),
        (world["other"], world["stranger"]),
    ):
        url = f"/journals/{journal}/pool"
        _protected(await ac.put(url, json=POOL_KEY, cookies=_as(user)))
        _protected(await ac.delete(url, cookies=_as(user)))


async def test_without_demo_mode_the_pool_connection_can_change(ac, pool, world):
    body = {"arn_base_url": "https://arn.example.org"}
    r = await ac.put("/admin/pool/settings", json=body, cookies=_as(ADMIN))
    assert r.status_code == 200, r.text
    r = await ac.put(
        f"/journals/{DEMO_JOURNAL_ID}/pool", json=POOL_KEY, cookies=_as(MANAGER)
    )
    assert r.status_code == 200, r.text


# ── Registration and the already-impossible attacks ───────────────────────


async def test_registration_is_off(ac, enabled):
    body = {"email": "new@example.org", "password": "Passw0rdGood", "full_name": "N"}
    assert (await ac.post("/auth/register", json=body)).status_code == 404


async def test_a_demo_account_cant_be_deleted_without_its_password(
    ac, enabled, seeded, db_session
):
    """No guard needed: deleting needs the password, which nobody knows."""
    r = await ac.request(
        "DELETE", "/auth/me", json={"password": "guess"}, cookies=_as(USER)
    )
    assert r.status_code == 403
    user = await db_session.get(User, USER)
    await db_session.refresh(user)
    assert user.is_active


async def test_a_demo_password_cant_be_reset_without_the_emailed_token(ac, enabled):
    """No guard needed: SMTP is off on the demo, so no one gets a token."""
    r = await ac.post(
        "/auth/password-reset/confirm",
        json={"token": "made-up", "new_password": "Passw0rdGood"},
    )
    assert r.status_code == 400
