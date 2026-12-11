"""
A journal's indexing settings (tasks/indexing X9): DOI prefix and suffix
pattern, Crossref depositor and credentials, the DOAJ key, auto-deposit
toggles. Secrets are encrypted and write-only. Real database (create_all).
"""

import json
import logging

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.secrets import decrypt_secret
from app.main import create_app
from app.models.domain_event import DomainEvent
from app.models.journal import Journal
from app.models.journal_indexing_settings import JournalIndexingSettings
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.user import User

PASSWORD = "Crossref-Secret-Canary-77"
DOAJ_KEY = "doaj-key-canary-1234567890"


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
    return f"/journals/{w.journal.id}/indexing-settings"


async def _row(db, w):
    found = await db.execute(
        select(JournalIndexingSettings)
        .where(JournalIndexingSettings.journal_id == w.journal.id)
        .execution_options(populate_existing=True)
    )
    return found.scalar_one_or_none()


async def test_defaults_before_anything_is_saved(world, client):
    r = await client.get(_url(world))
    assert r.status_code == 200, r.text
    assert r.json() == {
        "doi_prefix": None,
        "doi_suffix_pattern": "{short_name}.{n}",
        "crossref_depositor_name": None,
        "crossref_depositor_email": None,
        "crossref_username": None,
        "crossref_password_set": False,
        "doaj_api_key_set": False,
        "crossref_auto_deposit": False,
        "doaj_auto_deposit": False,
    }


async def test_saving_and_the_secrets_are_write_only(world, client, db_session, caplog):
    caplog.set_level(logging.DEBUG)
    r = await client.put(
        _url(world),
        json={
            "doi_prefix": "10.12345",
            "crossref_depositor_name": "Journal of Ecology",
            "crossref_depositor_email": "deposits@example.org",
            "crossref_username": "ecology",
            "crossref_password": PASSWORD,
            "doaj_api_key": DOAJ_KEY,
            "crossref_auto_deposit": True,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["crossref_password_set"], body["doaj_api_key_set"]) == (True, True)
    assert body["doi_prefix"] == "10.12345" and body["crossref_auto_deposit"] is True
    for response in (r, await client.get(_url(world))):
        assert PASSWORD not in response.text and DOAJ_KEY not in response.text
    assert all(PASSWORD not in m and DOAJ_KEY not in m for m in caplog.messages)

    row = await _row(db_session, world)
    # Encrypted at rest, and it decrypts back
    assert PASSWORD not in row.crossref_password_encrypted
    assert decrypt_secret(row.crossref_password_encrypted) == PASSWORD
    assert decrypt_secret(row.doaj_api_key_encrypted) == DOAJ_KEY


async def test_a_secret_is_kept_when_left_out_and_cleared_with_null(
    world, client, db_session
):
    await client.put(_url(world), json={"crossref_password": PASSWORD})
    await client.put(_url(world), json={"crossref_username": "renamed"})
    assert (await client.get(_url(world))).json()["crossref_password_set"] is True
    await client.put(_url(world), json={"crossref_password": None})
    assert (await client.get(_url(world))).json()["crossref_password_set"] is False
    assert (await _row(db_session, world)).crossref_password_encrypted is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("doi_prefix", "11.1234"),
        ("doi_prefix", "10.12"),
        ("doi_prefix", "10.1234/x"),
        ("doi_suffix_pattern", "{short_name}"),  # needs {n}
        ("doi_suffix_pattern", "{short_name}.{n}/{title}"),  # unknown token
        ("doi_suffix_pattern", "eco {n}"),  # a space
        ("crossref_depositor_email", "not-an-email"),
        ("crossref_password", ""),
    ],
)
async def test_validation(world, client, field, value):
    r = await client.put(_url(world), json={field: value})
    assert r.status_code == 422, (field, value, r.text)


async def test_good_patterns(world, client):
    for pattern in ("{short_name}.{n}", "eco-{n}", "{short_name}.2026.{n}"):
        r = await client.put(_url(world), json={"doi_suffix_pattern": pattern})
        assert r.status_code == 200, pattern


@pytest.mark.parametrize(
    ("who", "status"), [("eic", 403), ("outsider", 403), ("admin", 200)]
)
async def test_only_the_manager_or_a_super_admin(world, client, who, status):
    world.current = world.users[who]
    assert (await client.get(_url(world))).status_code == status
    assert (
        await client.put(_url(world), json={"doi_prefix": "10.1234"})
    ).status_code == status


async def test_each_save_records_which_fields_changed_never_their_values(
    world, client, db_session
):
    await client.put(
        _url(world), json={"doi_prefix": "10.1234", "crossref_password": PASSWORD}
    )
    [ev] = (
        await db_session.execute(
            select(DomainEvent).where(DomainEvent.type == "indexing.settings.changed")
        )
    ).scalars()
    assert sorted(ev.payload["fields"]) == ["crossref_password", "doi_prefix"]
    assert PASSWORD not in json.dumps(ev.payload)
    assert ev.actor_id == world.users["manager"].id
