"""
Journal provider keys (SPEC-ai-gateway R3; task G5): who may manage them,
that a key never comes back, the one default per journal, and the events.
Runs against the create_all test database; the connection test is stubbed.
"""

import logging
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models import ActorType, AIProviderConfig, DomainEvent
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.user import User

R = RoleEnum
SECRET = "sk-journal-secret-ABCD1234"


class World:
    pass


@pytest.fixture
async def world(db_session):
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


@pytest.fixture
def connection(monkeypatch):
    """The provider ping: records what it was given, answers ok."""
    from app.services import ai_provider_service

    calls = []

    async def ping(provider, api_key, base_url):
        calls.append((provider, api_key, base_url))
        return {"status": "ok", "provider": provider}

    monkeypatch.setattr(ai_provider_service, "_test_provider", ping)
    return calls


def _url(journal, *rest):
    return "/".join([f"/journals/{journal.id}/ai-providers", *rest])


async def _add(client, journal, provider="openai", key=SECRET, **extra):
    return await client.post(
        _url(journal), json={"provider": provider, "api_key": key, **extra}
    )


async def _configs(db_session, journal):
    rows = await db_session.execute(
        select(AIProviderConfig)
        .where(AIProviderConfig.journal_id == journal.id)
        .order_by(AIProviderConfig.created_at)
        .execution_options(populate_existing=True)
    )
    return rows.scalars().all()


async def _events(db_session):
    rows = await db_session.execute(
        select(DomainEvent)
        .where(DomainEvent.type.like("ai_gateway.%"))
        .order_by(DomainEvent.seq)
        .execution_options(populate_existing=True)
    )
    return rows.scalars().all()


# ── Who (criterion 4, first half) ─────────────────────────────────────────


@pytest.mark.parametrize("who", ["manager", "admin"])
async def test_manager_and_admin_manage_keys(world, client, connection, who):
    world.current = getattr(world, who)
    r = await _add(client, world.journal)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert (await client.get(_url(world.journal))).status_code == 200
    assert (await client.post(_url(world.journal, cid, "test"))).json()[
        "status"
    ] == "ok"
    assert (await client.post(_url(world.journal, cid, "default"))).status_code == 200
    assert (await client.delete(_url(world.journal, cid))).status_code == 204


@pytest.mark.parametrize("who", ["editor", "other_manager"])
async def test_others_get_403_everywhere(world, client, connection, db_session, who):
    world.current = world.manager
    cid = (await _add(client, world.journal)).json()["id"]
    world.current = getattr(world, who)
    for method, path in (
        ("get", _url(world.journal)),
        ("post", _url(world.journal)),
        ("delete", _url(world.journal, cid)),
        ("post", _url(world.journal, cid, "test")),
        ("post", _url(world.journal, cid, "default")),
    ):
        kwargs = (
            {"json": {"provider": "openai", "api_key": "x"}}
            if path == _url(world.journal) and method == "post"
            else {}
        )
        r = await getattr(client, method)(path, **kwargs)
        assert r.status_code == 403, (method, path)
    assert len(await _configs(db_session, world.journal)) == 1
    assert connection == []


async def test_a_config_of_another_journal_is_404(world, client, connection):
    world.current = world.other_manager
    cid = (await _add(client, world.other)).json()["id"]
    world.current = world.manager
    for method, path in (
        ("delete", _url(world.journal, cid)),
        ("post", _url(world.journal, cid, "test")),
        ("post", _url(world.journal, cid, "default")),
    ):
        assert (await getattr(client, method)(path)).status_code == 404
    assert connection == []


async def test_personal_keys_are_not_journal_keys(world, client):
    personal = (
        await client.post(
            "/ai-providers/", json={"provider": "openai", "api_key": "sk-mine-1234"}
        )
    ).json()
    assert (await client.get(_url(world.journal))).json()["items"] == []
    assert (await client.delete(_url(world.journal, personal["id"]))).status_code == 404
    journal = (await _add(client, world.journal)).json()
    personal_ids = [
        c["id"] for c in (await client.get("/ai-providers/")).json()["items"]
    ]
    assert journal["id"] not in personal_ids


async def test_personal_list_says_whether_ai_is_on(client, monkeypatch):
    from app.core.config import settings

    assert (await client.get("/ai-providers/")).json()["ai_enabled"] is True
    monkeypatch.setattr(settings, "feature_ai_reviewer", False)
    assert (await client.get("/ai-providers/")).json()["ai_enabled"] is False


# ── The key never comes back ──────────────────────────────────────────────


async def test_no_response_or_log_line_contains_the_key(
    world, client, connection, caplog
):
    caplog.set_level(logging.DEBUG)
    bodies = []
    r = await _add(client, world.journal, preferred_model="gpt-4o")
    bodies.append(r.text)
    cid = r.json()["id"]
    bodies.append((await client.get(_url(world.journal))).text)
    bodies.append((await client.post(_url(world.journal, cid, "test"))).text)
    bodies.append((await client.post(_url(world.journal, cid, "default"))).text)
    bodies.append((await _add(client, world.journal, key=SECRET + "-new")).text)
    for text in bodies:
        assert SECRET not in text
    assert all(SECRET not in rec.getMessage() for rec in caplog.records)
    # The ping got the real key, server side.
    assert connection == [("openai", SECRET, None)]


async def test_list_shows_provider_model_default_and_last_four(world, client):
    await _add(client, world.journal, preferred_model="gpt-4o")
    await _add(client, world.journal, provider="anthropic", key="short")
    items = (await client.get(_url(world.journal))).json()["items"]
    first, second = items
    assert {
        k: first[k] for k in ("provider", "preferred_model", "is_default", "key_last4")
    } == {
        "provider": "openai",
        "preferred_model": "gpt-4o",
        "is_default": True,
        "key_last4": "1234",
    }
    assert "api_key" not in first and "encrypted_api_key" not in first
    # A key too short to show any of it safely shows none.
    assert (second["provider"], second["is_default"], second["key_last4"]) == (
        "anthropic",
        False,
        None,
    )


# ── One default ───────────────────────────────────────────────────────────


async def test_the_first_key_is_the_default_and_a_new_default_moves_it(
    world, client, db_session
):
    a = (await _add(client, world.journal)).json()
    b = (await _add(client, world.journal, provider="anthropic")).json()
    assert (a["is_default"], b["is_default"]) == (True, False)
    c = (await _add(client, world.journal, provider="google", is_default=True)).json()
    assert c["is_default"] is True
    defaults = [x.id for x in await _configs(db_session, world.journal) if x.is_default]
    assert [str(d) for d in defaults] == [c["id"]]

    r = await client.post(_url(world.journal, b["id"], "default"))
    assert r.json()["is_default"] is True
    defaults = [
        str(x.id) for x in await _configs(db_session, world.journal) if x.is_default
    ]
    assert defaults == [b["id"]]


async def test_deleting_the_default_passes_it_on_or_leaves_none(
    world, client, db_session
):
    a = (await _add(client, world.journal)).json()
    b = (await _add(client, world.journal, provider="anthropic")).json()
    await client.delete(_url(world.journal, a["id"]))
    (left,) = await _configs(db_session, world.journal)
    assert (str(left.id), left.is_default) == (b["id"], True)
    await client.delete(_url(world.journal, b["id"]))
    assert await _configs(db_session, world.journal) == []


async def test_adding_the_same_provider_again_replaces_its_key(
    world, client, db_session
):
    from app.services.ai_provider_service import AIProviderService

    first = (await _add(client, world.journal)).json()
    again = (
        await _add(
            client, world.journal, key="sk-replaced-9999", preferred_model="gpt-4o-mini"
        )
    ).json()
    assert again["id"] == first["id"] and again["key_last4"] == "9999"
    (config,) = await _configs(db_session, world.journal)
    assert (
        AIProviderService().decrypt_key(config.encrypted_api_key) == "sk-replaced-9999"
    )
    assert config.owner_id is None and config.is_default


async def test_fake_and_unknown_providers_are_refused(world, client):
    for provider in ("fake", "acme"):
        assert (await _add(client, world.journal, provider=provider)).status_code == 422


# ── Events ────────────────────────────────────────────────────────────────


async def test_add_and_remove_emit_events_with_ids_only(world, client, db_session):
    cid = (await _add(client, world.journal)).json()["id"]
    await _add(
        client, world.journal, key="sk-replaced-9999"
    )  # a replaced key isn't a new config
    await client.delete(_url(world.journal, cid))
    events = await _events(db_session)
    assert [
        (e.type, e.journal_id, e.actor_type, e.actor_id, e.payload) for e in events
    ] == [
        (
            "ai_gateway.provider_config.added",
            world.journal.id,
            ActorType.USER,
            world.manager.id,
            {"config_id": cid},
        ),
        (
            "ai_gateway.provider_config.removed",
            world.journal.id,
            ActorType.USER,
            world.manager.id,
            {"config_id": cid},
        ),
    ]


async def test_unknown_journal_is_404(world, client):
    r = await client.get(f"/journals/{uuid.uuid4()}/ai-providers")
    assert r.status_code == 404


async def test_internal_base_url_is_refused_on_the_journal_route(
    world, client, monkeypatch
):
    """SSRF guard, as on the personal route: DNS is resolved before storing."""
    import socket

    from app.core import url_safety

    def resolve(host, *_a, **_k):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 0))]

    monkeypatch.setattr(url_safety.socket, "getaddrinfo", resolve)
    r = await _add(
        client,
        world.journal,
        provider="azure_openai",
        base_url="https://sneaky.example",
    )
    assert r.status_code == 400
