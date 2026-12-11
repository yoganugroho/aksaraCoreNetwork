"""
A journal's APC prices and how to pay them: manager-only settings, shown
on the public journal page. Show-only; no payment code. Real database
(create_all).
"""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models.domain_event import DomainEvent
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.user import User

ACCOUNT = {
    "label": "Domestic",
    "bank_name": "Bank Negara Indonesia",
    "account_holder": "Yayasan Jurnal Ekologi",
    "account_number": "0123456789",
    "currency": "IDR",
}


class World:
    pass


@pytest.fixture
async def world(db_session):
    w = World()
    users = {}
    for name in ("manager", "eic", "admin", "outsider"):
        users[name] = User(
            email=f"{name}@example.org", hashed_password="x", full_name=name.title()
        )
    w.journal = Journal(
        name="Journal of Ecology", short_name="eco", primary_language="en"
    )
    db_session.add_all([*users.values(), w.journal])
    await db_session.flush()
    for name, role, journal in (
        ("manager", RoleEnum.JOURNAL_MANAGER, w.journal.id),
        ("eic", RoleEnum.EDITOR_IN_CHIEF, w.journal.id),
        ("admin", RoleEnum.SUPER_ADMIN, None),
    ):
        db_session.add(
            JournalMembership(user_id=users[name].id, journal_id=journal, role=role)
        )
    await db_session.commit()
    w.users = users
    w.current = users["manager"]
    return w


@pytest.fixture
async def client(world, db_session):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: world.current
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


def _url(w):
    return f"/journals/{w.journal.id}/apc-settings"


async def test_defaults_before_anything_is_saved(world, client):
    r = await client.get(_url(world))
    assert r.status_code == 200, r.text
    assert r.json() == {
        "local_amount": None,
        "local_currency": None,
        "intl_amount": None,
        "intl_currency": "USD",
        "bank_accounts": [],
        "paypal": None,
        "note": None,
    }


async def test_saving_everything(world, client):
    r = await client.put(
        _url(world),
        json={
            "local_amount": "1500000",
            "local_currency": "idr",
            "intl_amount": 150,
            "bank_accounts": [
                ACCOUNT,
                {
                    **ACCOUNT,
                    "label": "International",
                    "currency": "USD",
                    "swift_bic": "bnin idja",
                },
            ],
            "paypal": "https://paypal.me/jurnalekologi",
            "note": "Waivers for authors from low-income countries.",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["local_amount"], body["local_currency"]) == (1500000, "IDR")
    assert (body["intl_amount"], body["intl_currency"]) == (150, "USD")
    assert body["bank_accounts"][0]["swift_bic"] is None
    # Typed with spaces and in lower case, kept normalized
    assert body["bank_accounts"][1]["swift_bic"] == "BNINIDJA"
    assert (await client.get(_url(world))).json() == body


async def test_only_the_fields_sent_change_and_null_clears(world, client):
    await client.put(
        _url(world), json={"intl_amount": 100, "paypal": "pay@example.org"}
    )
    await client.put(_url(world), json={"note": "Hello"})
    body = (await client.get(_url(world))).json()
    assert (body["intl_amount"], body["paypal"], body["note"]) == (
        100,
        "pay@example.org",
        "Hello",
    )
    await client.put(_url(world), json={"paypal": None, "intl_currency": None})
    body = (await client.get(_url(world))).json()
    assert body["paypal"] is None and body["intl_currency"] == "USD"


@pytest.mark.parametrize(
    "body",
    [
        {"bank_accounts": [{**ACCOUNT, "swift_bic": "BNIN"}]},
        {"bank_accounts": [{**ACCOUNT, "swift_bic": "BNINIDJAXX"}]},  # 10 chars
        {"bank_accounts": [{**ACCOUNT, "swift_bic": "1NINIDJA"}]},
        {"bank_accounts": [ACCOUNT, ACCOUNT, ACCOUNT]},  # at most two
        {"bank_accounts": [{**ACCOUNT, "account_number": ""}]},
        {"bank_accounts": [{**ACCOUNT, "iban": "x"}]},  # unknown field
        {"local_currency": "RUPIAH"},
        {"intl_amount": -1},
        {"intl_amount": "1.234"},
        {"paypal": "not a paypal"},
        {"paypal": "https://evil.example.com/paypal.me"},
        {"price": 1},  # unknown field
    ],
)
async def test_validation(world, client, body):
    r = await client.put(_url(world), json=body)
    assert r.status_code == 422, (body, r.text)


async def test_good_swift_codes(world, client):
    for code in ("BNINIDJA", "BNINIDJAXXX", "DEUTDEFF500"):
        r = await client.put(
            _url(world), json={"bank_accounts": [{**ACCOUNT, "swift_bic": code}]}
        )
        assert r.status_code == 200, code


async def test_a_local_price_needs_its_currency(world, client):
    r = await client.put(_url(world), json={"local_amount": 100})
    assert r.status_code == 422
    assert r.json()["detail"]["errors"][0]["field"] == "local_currency"
    assert (await client.get(_url(world))).json()["local_amount"] is None


@pytest.mark.parametrize(
    ("who", "status"), [("eic", 403), ("outsider", 403), ("admin", 200)]
)
async def test_only_the_manager_or_a_super_admin(world, client, who, status):
    world.current = world.users[who]
    assert (await client.get(_url(world))).status_code == status
    assert (
        await client.put(_url(world), json={"intl_amount": 10})
    ).status_code == status


async def test_each_save_records_which_fields_changed(world, client, db_session):
    await client.put(_url(world), json={"intl_amount": 10, "note": "Waivers"})
    [ev] = (
        await db_session.execute(
            select(DomainEvent).where(DomainEvent.type == "apc.settings.changed")
        )
    ).scalars()
    assert ev.payload == {"fields": ["intl_amount", "note"]}
    assert ev.actor_id == world.users["manager"].id
