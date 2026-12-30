"""
The publisher portal: the public profile with every journal, and the super
admin settings. Runs against the create_all test database with storage
replaced by an in-memory fake.
"""

import io

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.user import User
from app.services.storage_service import StorageService

R = RoleEnum


class World:
    pass


@pytest.fixture
def store(monkeypatch):
    objects: dict[str, bytes] = {}
    deleted: list[str] = []

    monkeypatch.setattr(StorageService, "__init__", lambda self: None)
    monkeypatch.setattr(
        StorageService,
        "upload",
        lambda self, key, f, content_type: objects.__setitem__(key, f.read()) or key,
    )
    monkeypatch.setattr(
        StorageService,
        "open_object",
        lambda self, key: (iter([objects[key]]), len(objects[key])),
    )

    def delete(self, key):
        deleted.append(key)
        objects.pop(key, None)

    monkeypatch.setattr(StorageService, "delete_file", delete)
    return objects, deleted


@pytest.fixture
async def world(db_session):
    w = World()
    w.admin = User(email="admin@example.org", hashed_password="x", full_name="A")
    w.manager = User(email="manager@example.org", hashed_password="x", full_name="M")
    w.open = Journal(
        name="Journal of Ecology", short_name="eco", open_for_submissions=True
    )
    w.closed = Journal(
        name="Archive of Botany", short_name="bot", custom_domain="bot.example.org"
    )
    db_session.add_all([w.admin, w.manager, w.open, w.closed])
    await db_session.flush()
    db_session.add_all(
        [
            JournalMembership(user_id=w.admin.id, journal_id=None, role=R.SUPER_ADMIN),
            JournalMembership(
                user_id=w.manager.id, journal_id=w.open.id, role=R.JOURNAL_MANAGER
            ),
        ]
    )
    await db_session.commit()
    w.current = w.admin
    return w


@pytest.fixture
async def client(world, db_session, store):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: world.current
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


def _png(size=(1200, 600)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (30, 90, 60)).save(out, format="PNG")
    return out.getvalue()


async def _upload(client, data, name="logo.png", image="logo"):
    return await client.post(
        f"/admin/publisher/{image}",
        files={"file": (name, data, "application/octet-stream")},
    )


def _fields(r) -> set[str]:
    return {e["field"] for e in r.json()["detail"]["errors"]}


# ── Public ────────────────────────────────────────────────────────────────


async def test_defaults_before_anything_is_saved(client):
    body = (await client.get("/public/publisher")).json()
    assert body["home_page"] == "MARKETING"
    assert (body["name"], body["logo"], body["accent"]) == (None, None, None)
    assert body["cover"] is None


async def test_lists_every_journal_by_name_closed_ones_marked(client):
    journals = (await client.get("/public/publisher")).json()["journals"]
    assert [(j["short_name"], j["open_for_submissions"]) for j in journals] == [
        ("bot", False),
        ("eco", True),
    ]
    assert journals[0]["custom_domain"] == "bot.example.org"
    assert set(journals[0]) == {
        "name",
        "short_name",
        "description",
        "open_for_submissions",
        "custom_domain",
        "logo",
    }


async def test_journal_logo_is_listed(client, world):
    world.current = world.manager
    r = await client.post(
        f"/journals/{world.open.id}/assets",
        data={"kind": "LOGO"},
        files={"file": ("l.png", _png(), "application/octet-stream")},
    )
    assert r.status_code == 201
    eco = (await client.get("/public/publisher")).json()["journals"][1]
    assert eco["logo"]["url"] == r.json()["url"]


# ── Admin ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.get("/admin/publisher"),
        lambda c: c.patch("/admin/publisher", json={"name": "X"}),
        lambda c: c.delete("/admin/publisher/logo"),
        lambda c: _upload(c, _png(), image="cover"),
        lambda c: c.delete("/admin/publisher/cover"),
    ],
)
async def test_only_super_admins(client, world, call):
    world.current = world.manager
    assert (await call(client)).status_code == 403


async def test_save_and_read_back(client):
    r = await client.patch(
        "/admin/publisher",
        json={
            "name": "  Eco Press ",
            "about": "A society press.",
            "contact_email": "office@eco.example.org",
            "website_url": "https://eco.example.org",
            "address": " Jl. Merdeka 1\nBanda Aceh 23111 ",
            "accent": "#1E3A5F",
            "home_page": "PORTAL",
        },
    )
    assert r.status_code == 200
    body = (await client.get("/public/publisher")).json()
    assert (body["name"], body["accent"], body["home_page"]) == (
        "Eco Press",
        "#1e3a5f",
        "PORTAL",
    )
    assert body["address"] == "Jl. Merdeka 1\nBanda Aceh 23111"
    # Only the fields sent change; an empty string clears
    await client.patch("/admin/publisher", json={"about": ""})
    body = (await client.get("/admin/publisher")).json()
    assert (body["about"], body["name"], body["home_page"]) == (
        None,
        "Eco Press",
        "PORTAL",
    )


@pytest.mark.parametrize(
    "typed, kept",
    [
        ("+62 812-3456-7890", "6281234567890"),
        ("0062 (812) 3456 7890", "6281234567890"),
        ("https://wa.me/6281234567890", "6281234567890"),
        ("\u202a+62 812\u20113456\u20117890\u202c", "6281234567890"),  # from a phone
        ("", None),
        ("0812 3456 7890", 422),  # no country code
        ("https://wa.me/message/ABC123", 422),
        ("+62 812 3456 7890 ext 4", 422),
        ("+62 812", 422),
    ],
)
async def test_whatsapp_is_kept_as_wa_me_takes_it(client, typed, kept):
    r = await client.patch("/admin/publisher", json={"whatsapp": typed})
    if kept == 422:
        assert (r.status_code, _fields(r)) == (422, {"whatsapp"})
    else:
        assert (await client.get("/public/publisher")).json()["whatsapp"] == kept


async def test_invalid_fields(client):
    r = await client.patch(
        "/admin/publisher",
        json={
            "accent": "#eeeeee",
            "contact_email": "not-an-email",
            "website_url": "javascript:alert(1)",
            "address": "x" * 501,
            "home_page": None,
        },
    )
    assert r.status_code == 422
    assert _fields(r) == {
        "accent",
        "address",
        "contact_email",
        "website_url",
        "home_page",
    }


async def test_logo_replaces_the_old_one(client, store):
    objects, deleted = store
    first = (await _upload(client, _png())).json()["logo"]
    second = await _upload(client, _png((400, 400)))
    assert second.status_code == 200
    logo = second.json()["logo"]
    assert (logo["width"], logo["height"]) == (400, 400)
    first_key = "publisher/branding/" + first["url"].rsplit("/", 1)[1]
    assert deleted == [first_key] and len(objects) == 1

    served = await client.get(logo["url"])
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/webp"
    assert "immutable" in served.headers["cache-control"]
    assert (await client.get(first["url"])).status_code == 404


async def test_logo_rejects_svg_and_can_be_removed(client, store):
    r = await _upload(client, b"<svg xmlns='http://www.w3.org/2000/svg'/>", "x.svg")
    assert r.status_code == 415 and _fields(r) == {"file"}

    await _upload(client, _png())
    r = await client.delete("/admin/publisher/logo")
    assert r.status_code == 200 and r.json()["logo"] is None
    assert store[0] == {}


async def test_cover_is_kept_apart_from_the_logo(client, store):
    logo = (await _upload(client, _png())).json()["logo"]
    r = await _upload(client, _png((3000, 1500)), image="cover")
    assert r.status_code == 200
    cover = r.json()["cover"]
    assert (cover["width"], cover["height"]) == (2400, 1200)  # wider than a logo may be
    assert r.json()["logo"] == logo
    assert (await client.get("/public/publisher")).json()["cover"] == cover
    served = await client.get(cover["url"])
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/webp"
    # One image's id doesn't open the other
    assert (
        await client.get(cover["url"].replace("/cover/", "/logo/"))
    ).status_code == 404

    r = await client.delete("/admin/publisher/cover")
    assert r.json()["cover"] is None and r.json()["logo"] == logo
    assert list(store[0]) == ["publisher/branding/" + logo["url"].rsplit("/", 1)[1]]


async def test_cover_may_be_bigger_than_a_logo_but_not_over_5_mb(client):
    padded = _png() + b"\0" * (2 * 1024 * 1024)  # 2 MB, still a valid PNG
    assert (await _upload(client, padded)).status_code == 413
    assert (await _upload(client, padded, image="cover")).status_code == 200
    huge = _png() + b"\0" * (5 * 1024 * 1024)
    assert (await _upload(client, huge, image="cover")).status_code == 413
