"""
Installing and serving language packs (tasks/web-i18n L3): the API, the
command line, and the migration. Real database (create_all, and Alembic for
the migration test).
"""

import json

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.cli import language_pack as cli
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.i18n import service
from app.main import create_app
from app.models.language_pack import LanguagePack

from . import test_events_api as _events

world = _events.world

PACK = {
    "format": 1,
    "locale": "id",
    "name": "Bahasa Indonesia",
    "version": "1.0.0",
    "messages": {
        "auth": {"login": {"title": "Masuk"}},
        "nav": {"version": "Versi {version}"},
    },
}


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
async def admin(world):
    world.current = await world.user("root@example.org", platform=True)
    return world.current


async def _install(client, pack=PACK):
    return await client.post(
        "/admin/language-packs",
        content=json.dumps(pack),
        headers={"Content-Type": "application/json"},
    )


async def test_install_and_serve(client, world, admin, db_session):
    r = await _install(client)
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["locale"], body["version"], body["translated"]) == ("id", "1.0.0", 2)
    assert body["installed_by"] == str(admin.id)
    assert 0 < body["coverage"] < 1 and body["dropped"] == []

    # Public: no one signed in
    world.current = None
    listed = await client.get("/i18n/packs")
    assert listed.status_code == 200
    assert [p["locale"] for p in listed.json()] == ["id"]
    # Never reused unasked: a stale list hides a pack just installed
    assert listed.headers["cache-control"] == "no-cache"
    one = await client.get("/i18n/packs/id")
    assert one.headers["cache-control"] == "public, max-age=300"
    assert one.json()["messages"] == PACK["messages"]
    assert (await client.get("/i18n/packs/fr")).status_code == 404
    world.current = admin

    # Replacing it: a new version, one row
    r = await _install(
        client,
        {
            **PACK,
            "version": "1.1.0",
            "messages": {"nav": {"version": "Versi {version}"}},
        },
    )
    assert r.status_code == 201 and r.json()["translated"] == 1
    rows = (await db_session.execute(select(LanguagePack))).scalars().all()
    assert [(p.locale, p.version) for p in rows] == [("id", "1.1.0")]


async def test_a_refused_pack_lists_every_problem(client, admin):
    bad = {
        **PACK,
        "messages": {"nav": {"version": "Versi {versi}", "more": "+{n} lagi"}},
    }
    r = await _install(client, bad)
    assert r.status_code == 422
    errors = r.json()["detail"]["errors"]
    assert {e["field"] for e in errors} == {"nav.version", "nav.more"}
    assert (await _install(client, {**PACK, "locale": "en"})).status_code == 422
    r = await client.post(
        "/admin/language-packs",
        content=b"{not json",
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 422


async def test_too_big_is_413(client, admin, monkeypatch):
    monkeypatch.setattr(service, "MAX_PACK", 100)
    assert (await _install(client)).status_code == 413


async def test_remove(client, admin):
    await _install(client)
    assert [
        p["locale"] for p in (await client.get("/admin/language-packs")).json()
    ] == ["id"]
    assert (await client.delete("/admin/language-packs/id")).status_code == 204
    assert (await client.delete("/admin/language-packs/id")).status_code == 404
    assert (await client.delete("/admin/language-packs/en")).status_code == 409
    assert (await client.get("/i18n/packs")).json() == []


@pytest.mark.parametrize("method", ["post", "get", "delete"])
async def test_only_a_super_admin_manages_packs(client, world, method):
    world.current = await world.user("editor@example.org")
    url = "/admin/language-packs" + ("/id" if method == "delete" else "")
    kwargs = {"content": json.dumps(PACK)} if method == "post" else {}
    assert (await getattr(client, method)(url, **kwargs)).status_code == 403


async def test_the_cli(world, db_session, tmp_path, capsys):
    path = tmp_path / "id.json"
    path.write_text(json.dumps(PACK))
    assert await cli.run(["install", str(path)]) == 0
    assert "Installed Bahasa Indonesia (id) 1.0.0: 2 of" in capsys.readouterr().out
    assert await cli.run(["list"]) == 0
    assert capsys.readouterr().out.startswith("id\tBahasa Indonesia\t1.0.0\t2/")

    path.write_text(json.dumps({**PACK, "messages": {"nav": {"version": "Versi"}}}))
    assert await cli.run(["install", str(path)]) == 2
    assert "nav.version" in capsys.readouterr().err
    assert await cli.run(["remove", "id"]) == 0
    assert await cli.run(["remove", "id"]) == 2
    assert await db_session.scalar(select(LanguagePack.locale)) is None


# ── The packs that come with the app ──────────────────────────────────────


@pytest.fixture
def bundled(tmp_path, monkeypatch):
    """Ships the given version of PACK with the app."""
    monkeypatch.setattr(service, "BUNDLED", tmp_path)

    def ship(version, **over):
        pack = {**PACK, "version": version, **over}
        (tmp_path / "id.json").write_text(json.dumps(pack))

    return ship


async def _deploy(db, capsys):
    """What the migrate step runs; the installed version afterwards."""
    assert await cli.run(["install-bundled"]) == 0
    print(capsys.readouterr().out)
    db.expire_all()
    return await db.scalar(select(LanguagePack.version))


async def test_a_new_install_gets_the_bundled_packs(db_session, bundled, capsys):
    bundled("1.9.0")
    assert await _deploy(db_session, capsys) == "1.9.0"


async def test_a_deploy_updates_an_older_pack_only(world, db_session, bundled, capsys):
    await service.install(db_session, {**PACK, "version": "1.9.0"}, None)
    bundled("1.10.0")  # newer, though it sorts before 1.9.0 as text
    assert await _deploy(db_session, capsys) == "1.10.0"
    # An admin's own, higher version stays
    await service.install(db_session, {**PACK, "version": "2.0"}, None)
    assert await _deploy(db_session, capsys) == "2.0"


async def test_a_removed_pack_stays_removed(world, db_session, bundled, capsys):
    await world.user("root@example.org")  # an install in use
    bundled("1.10.0")
    assert await _deploy(db_session, capsys) is None


async def test_a_bad_bundled_pack_never_stops_a_deploy(db_session, bundled, capsys):
    bundled("1.0.0", messages={"nav": {"version": "Versi"}})
    assert await cli.run(["install-bundled"]) == 0
    assert "nav.version" in capsys.readouterr().err


# ── A person's interface language (L4) ────────────────────────────────────


async def test_choosing_an_interface_language(client, world, admin):
    await _install(client)
    world.current = await world.user("editor@example.org")
    me = (await client.get("/auth/me")).json()
    assert me["ui_language"] is None  # English until chosen

    r = await client.put("/auth/me/ui-language", json={"ui_language": "id"})
    assert r.status_code == 200 and r.json() == {"ui_language": "id"}
    assert (await client.get("/auth/me")).json()["ui_language"] == "id"

    # Only English or an installed pack
    r = await client.put("/auth/me/ui-language", json={"ui_language": "fr"})
    assert r.status_code == 422
    for english in ("en", None):
        r = await client.put("/auth/me/ui-language", json={"ui_language": english})
        assert r.json() == {"ui_language": None}
