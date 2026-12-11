"""
Journal custom domain (SPEC-journal-setup R10): the manager sets it through
the settings PATCH, it's unique, the public page can be fetched by it, and
the on-demand TLS check only allows claimed domains.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.journal_setup.validators import check_custom_domain
from app.main import create_app
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.user import User


@pytest.mark.parametrize(
    "value, stored",
    [
        ("Journal.University.edu", "journal.university.edu"),
        ("ecology.example.org.", "ecology.example.org"),
        ("  jae.ac.id ", "jae.ac.id"),
    ],
)
def test_domain_is_normalised(value, stored):
    assert check_custom_domain(value) == stored


@pytest.mark.parametrize(
    "bad",
    [
        "https://journal.example.org",
        "journal.example.org/path",
        "journal.example.org:8443",
        "localhost",
        "10.0.0.1",
        "-bad.example.org",
        "under_score.example.org",
        "nodot",
    ],
)
def test_malformed_domain_is_refused(bad):
    with pytest.raises(ValueError):
        check_custom_domain(bad)


def test_platform_host_is_refused(monkeypatch):
    monkeypatch.setattr(settings, "public_web_url", "https://journals.example.org")
    with pytest.raises(ValueError, match="platform"):
        check_custom_domain("journals.example.org")


def test_dot_localhost_only_in_debug(monkeypatch):
    monkeypatch.setattr(settings, "debug", True)
    assert check_custom_domain("eco.localhost") == "eco.localhost"
    monkeypatch.setattr(settings, "debug", False)
    with pytest.raises(ValueError):
        check_custom_domain("eco.localhost")


class World:
    pass


@pytest.fixture
async def world(db_session):
    w = World()
    w.manager = User(email="m@example.org", hashed_password="x", full_name="M")
    w.editor = User(email="e@example.org", hashed_password="x", full_name="E")
    w.other_manager = User(email="o@example.org", hashed_password="x", full_name="O")
    w.journal = Journal(name="Journal of Ecology", short_name="eco")
    w.other = Journal(name="Other", short_name="other")
    db_session.add_all([w.manager, w.editor, w.other_manager, w.journal, w.other])
    await db_session.flush()
    db_session.add_all(
        [
            JournalMembership(
                user_id=w.manager.id,
                journal_id=w.journal.id,
                role=RoleEnum.JOURNAL_MANAGER,
            ),
            JournalMembership(
                user_id=w.editor.id,
                journal_id=w.journal.id,
                role=RoleEnum.EDITOR_IN_CHIEF,
            ),
            JournalMembership(
                user_id=w.other_manager.id,
                journal_id=w.other.id,
                role=RoleEnum.JOURNAL_MANAGER,
            ),
        ]
    )
    await db_session.commit()
    w.current = w.manager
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


async def _set(client, journal, domain):
    return await client.patch(
        f"/journals/{journal.id}/settings", json={"custom_domain": domain}
    )


async def test_manager_sets_and_clears_the_domain(client, world):
    r = await _set(client, world.journal, "Journal.Example.org")
    assert r.status_code == 200, r.text
    assert r.json()["custom_domain"] == "journal.example.org"
    r = await _set(client, world.journal, None)
    assert r.status_code == 200 and r.json()["custom_domain"] is None


async def test_editor_cannot_set_the_domain(client, world):
    world.current = world.editor
    assert (await _set(client, world.journal, "journal.example.org")).status_code == 403


async def test_two_journals_cannot_share_a_domain(client, world):
    assert (await _set(client, world.journal, "journal.example.org")).status_code == 200
    world.current = world.other_manager
    r = await _set(client, world.other, "JOURNAL.example.org")
    assert r.status_code == 422
    assert r.json()["detail"]["errors"] == [
        {"field": "custom_domain", "message": "Another journal uses this domain"}
    ]


async def test_public_lookup_by_domain(client, world):
    await _set(client, world.journal, "journal.example.org")
    r = await client.get("/public/journals/by-domain/Journal.Example.org")
    assert r.status_code == 200
    body = r.json()
    assert (body["short_name"], body["custom_domain"]) == ("eco", "journal.example.org")
    assert (
        await client.get("/public/journals/by-domain/nobody.example.org")
    ).status_code == 404


async def test_tls_ask_allows_only_claimed_domains(client, world):
    await _set(client, world.journal, "journal.example.org")
    assert (
        await client.get("/public/domains/allowed?domain=journal.example.org")
    ).status_code == 200
    assert (
        await client.get("/public/domains/allowed?domain=evil.example.org")
    ).status_code == 404
