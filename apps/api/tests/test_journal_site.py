"""
Journal public site (SPEC-journal-setup R8, R9): branding presets through the
settings PATCH, branding images, the editorial board, and what the public
endpoints return. Runs against the create_all test database with storage
replaced by an in-memory fake.
"""

import io

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.journal_setup.branding import check_accent, contrast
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
    """Objects by key; deleted keys are recorded."""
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

    def user(name):
        return User(
            email=f"{name}@example.org", hashed_password="x", full_name=name.title()
        )

    w.manager, w.editor, w.stranger, w.other_manager = (
        user("manager"),
        user("editor"),
        user("stranger"),
        user("othermanager"),
    )
    w.journal = Journal(name="Journal of Ecology", short_name="eco")
    w.other = Journal(name="Other Journal", short_name="other")
    db_session.add_all(
        [w.manager, w.editor, w.stranger, w.other_manager, w.journal, w.other]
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
        ]
    )
    await db_session.commit()
    w.current = w.manager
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


def _png(size=(1200, 800), exif_gps=False) -> bytes:
    img = Image.new("RGB", size, (30, 90, 60))
    out = io.BytesIO()
    if exif_gps:
        exif = Image.Exif()
        exif[0x010F] = "SecretCam"  # Make
        exif[0x8825] = {2: (1.0, 2.0, 3.0)}  # GPSInfo
        img.save(out, format="JPEG", exif=exif)
    else:
        img.save(out, format="PNG")
    return out.getvalue()


async def _upload(client, journal, kind, data, name="img.png"):
    return await client.post(
        f"/journals/{journal.id}/assets",
        data={"kind": kind},
        files={"file": (name, data, "application/octet-stream")},
    )


# ── Accent rule ────────────────────────────────────────────────────────────


def test_contrast_of_black_on_white_is_21():
    assert round(contrast((0, 0, 0), (255, 255, 255)), 1) == 21.0


def test_dark_accent_passes_and_is_lowercased():
    assert check_accent("#1E3A5F") == "#1e3a5f"


@pytest.mark.parametrize("bad", ["#ffcc00", "#a0c4ff", "1e3a5f", "#1e3a5", "red"])
def test_light_or_malformed_accent_is_refused(bad):
    with pytest.raises(ValueError):
        check_accent(bad)


async def test_presets_save_through_settings(client, world):
    r = await client.patch(
        f"/journals/{world.journal.id}/settings",
        json={
            "site_template": "COVER",
            "site_font": "PLEX_SERIF_SANS",
            "site_accent": "#1E3A5F",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["site_template"], body["site_font"], body["site_accent"]) == (
        "COVER",
        "PLEX_SERIF_SANS",
        "#1e3a5f",
    )


async def test_too_light_accent_is_a_problem_naming_the_field(client, world):
    r = await client.patch(
        f"/journals/{world.journal.id}/settings", json={"site_accent": "#ffcc00"}
    )
    assert r.status_code == 422
    errors = {e["field"]: e["message"] for e in r.json()["detail"]["errors"]}
    assert "Pick a darker shade" in errors["site_accent"]


async def test_editor_cannot_change_presets(client, world):
    world.current = world.editor
    r = await client.patch(
        f"/journals/{world.journal.id}/settings", json={"site_template": "MINIMAL"}
    )
    assert r.status_code == 403


# ── Images ─────────────────────────────────────────────────────────────────


async def test_logo_is_reencoded_resized_and_public(client, world, store):
    r = await _upload(client, world.journal, "LOGO", _png((2000, 1000)))
    assert r.status_code == 201, r.text
    logo = r.json()
    assert (logo["width"], logo["height"]) == (800, 400)  # capped at 800px
    assert logo["url"] == f"/public/journals/eco/assets/{logo['id']}"

    public = await client.get(logo["url"])
    assert public.status_code == 200
    assert public.headers["content-type"] == "image/webp"
    assert "immutable" in public.headers["cache-control"]
    assert (await client.get("/public/journals/eco")).json()["site"]["logo"][
        "width"
    ] == 800


async def test_exif_and_gps_are_stripped(client, world, store):
    objects, _ = store
    r = await _upload(
        client, world.journal, "BOARD_PHOTO", _png(exif_gps=True), "p.jpg"
    )
    assert r.status_code == 201, r.text
    stored = next(iter(objects.values()))
    with Image.open(io.BytesIO(stored)) as img:
        assert img.format == "WEBP"
        assert not img.getexif()
    assert b"SecretCam" not in stored


async def test_new_logo_replaces_and_deletes_the_old(client, world, store):
    _, deleted = store
    first = (await _upload(client, world.journal, "LOGO", _png())).json()
    second = (await _upload(client, world.journal, "LOGO", _png())).json()
    assert first["id"] != second["id"]
    assert len(deleted) == 1
    assert (await client.get(first["url"])).status_code == 404
    site = (await client.get(f"/journals/{world.journal.id}/site")).json()
    assert site["logo"]["id"] == second["id"]


async def test_svg_is_refused(client, world):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    r = await _upload(client, world.journal, "LOGO", svg, "logo.svg")
    assert r.status_code == 415


async def test_oversize_image_is_refused(client, world):
    r = await _upload(client, world.journal, "LOGO", _png() + b"\0" * (1024 * 1024))
    assert r.status_code == 413


async def test_only_the_manager_uploads(client, world):
    for who in (world.editor, world.stranger, world.other_manager):
        world.current = who
        assert (await _upload(client, world.journal, "LOGO", _png())).status_code == 403


async def test_asset_is_only_served_under_its_own_journal(client, world):
    logo = (await _upload(client, world.journal, "LOGO", _png())).json()
    assert (
        await client.get(f"/public/journals/other/assets/{logo['id']}")
    ).status_code == 404


# ── Editorial board ────────────────────────────────────────────────────────


async def test_board_add_order_and_public_listing(client, world):
    base = f"/journals/{world.journal.id}/board"
    photo = (await _upload(client, world.journal, "BOARD_PHOTO", _png())).json()
    await client.post(
        base,
        json={
            "name": "Ada Lovelace",
            "title": "Editor-in-Chief",
            "photo_asset_id": photo["id"],
        },
    )
    await client.post(
        base, json={"name": "Alan Turing", "orcid_ref": "0000-0002-1825-0097"}
    )
    site = (await client.get(f"/journals/{world.journal.id}/site")).json()
    assert [m["name"] for m in site["board"]] == ["Ada Lovelace", "Alan Turing"]

    ids = [m["id"] for m in site["board"]][::-1]
    r = await client.put(f"{base}/order", json={"ids": ids})
    assert r.status_code == 200
    assert [m["name"] for m in r.json()["board"]] == ["Alan Turing", "Ada Lovelace"]

    public = (await client.get("/public/journals/eco")).json()["board"]
    assert public[0] == {
        "name": "Alan Turing",
        "title": None,
        "affiliation": None,
        "orcid_ref": "0000-0002-1825-0097",
        "photo": None,
    }
    assert public[1]["photo"]["url"] == photo["url"]
    assert "id" not in public[0]


async def test_order_must_list_every_member_once(client, world):
    base = f"/journals/{world.journal.id}/board"
    r = (await client.post(base, json={"name": "Ada"})).json()
    only = r["board"][0]["id"]
    assert (
        await client.put(f"{base}/order", json={"ids": [only, only]})
    ).status_code == 422


async def test_bad_orcid_is_refused(client, world):
    r = await client.post(
        f"/journals/{world.journal.id}/board", json={"name": "Ada", "orcid_ref": "1234"}
    )
    assert r.status_code == 422
    assert r.json()["detail"]["errors"][0]["field"] == "orcid_ref"


async def test_photo_from_another_journal_is_refused(client, world):
    world.current = world.other_manager
    theirs = (await _upload(client, world.other, "BOARD_PHOTO", _png())).json()
    world.current = world.manager
    r = await client.post(
        f"/journals/{world.journal.id}/board",
        json={"name": "Ada", "photo_asset_id": theirs["id"]},
    )
    assert r.status_code == 422


async def test_removing_a_member_deletes_their_photo(client, world, store):
    _, deleted = store
    base = f"/journals/{world.journal.id}/board"
    photo = (await _upload(client, world.journal, "BOARD_PHOTO", _png())).json()
    member = (
        await client.post(base, json={"name": "Ada", "photo_asset_id": photo["id"]})
    ).json()["board"][0]
    r = await client.delete(f"{base}/{member['id']}")
    assert r.status_code == 200 and r.json()["board"] == []
    assert len(deleted) == 1


async def test_editor_reads_the_site_but_cannot_change_the_board(client, world):
    world.current = world.editor
    assert (await client.get(f"/journals/{world.journal.id}/site")).status_code == 200
    r = await client.post(f"/journals/{world.journal.id}/board", json={"name": "Ada"})
    assert r.status_code == 403


async def test_image_and_board_changes_are_events(client, world, db_session):
    from sqlalchemy import select

    from app.models import DomainEvent

    await _upload(client, world.journal, "LOGO", _png())
    await client.post(f"/journals/{world.journal.id}/board", json={"name": "Ada"})
    rows = await db_session.scalars(
        select(DomainEvent).where(
            DomainEvent.journal_id == world.journal.id,
            DomainEvent.type == "journal_setup.settings.changed",
        )
    )
    fields = sorted(f for e in rows for f in e.payload["fields"])
    assert fields == ["board", "site_logo"]


# ── Indexing badges ────────────────────────────────────────────────────────


async def test_indexers_add_order_and_public_listing(client, world):
    base = f"/journals/{world.journal.id}/indexers"
    logo = (await _upload(client, world.journal, "INDEXER_LOGO", _png())).json()
    r = await client.post(
        base,
        json={
            "name": " DOAJ ",
            "url": "https://doaj.org/toc/1234-5678",
            "logo_asset_id": logo["id"],
        },
    )
    assert r.status_code == 201
    await client.post(
        base, json={"name": "SINTA", "url": "https://sinta.kemdikbud.go.id"}
    )
    site = (await client.get(f"/journals/{world.journal.id}/site")).json()
    assert [i["name"] for i in site["indexers"]] == ["DOAJ", "SINTA"]

    ids = [i["id"] for i in site["indexers"]][::-1]
    r = await client.put(f"{base}/order", json={"ids": ids})
    assert [i["name"] for i in r.json()["indexers"]] == ["SINTA", "DOAJ"]

    public = (await client.get("/public/journals/eco")).json()["indexers"]
    assert public[0] == {
        "name": "SINTA",
        "url": "https://sinta.kemdikbud.go.id",
        "logo": None,
        "badge_url": None,
    }
    assert public[1]["logo"]["url"] == logo["url"]


SJR_BADGE = "https://www.scimagojr.com/journal_img.php?id=29431"


async def test_indexer_badge_is_saved_shown_and_cleared(client, world):
    base = f"/journals/{world.journal.id}/indexers"
    r = await client.post(
        base,
        json={
            "name": "SCImago",
            "url": "https://www.scimagojr.com/journalsearch.php?q=29431",
            "badge_url": f" {SJR_BADGE} ",
        },
    )
    assert r.status_code == 201
    entry = r.json()["indexers"][0]
    assert entry["badge_url"] == SJR_BADGE

    public = (await client.get("/public/journals/eco")).json()["indexers"]
    assert public[0]["badge_url"] == SJR_BADGE

    r = await client.put(
        f"{base}/{entry['id']}",
        json={"name": "SCImago", "url": entry["url"], "badge_url": "  "},
    )
    assert r.status_code == 200
    assert r.json()["indexers"][0]["badge_url"] is None


@pytest.mark.parametrize(
    "badge",
    [
        "http://www.scimagojr.com/journal_img.php?id=1",
        "https://evil.example/badge.png",
        "https://openjr.org.evil.example/badge.svg",
        "javascript:alert(1)",
    ],
)
async def test_indexer_badge_must_come_from_an_allowed_host(client, world, badge):
    r = await client.post(
        f"/journals/{world.journal.id}/indexers",
        json={"name": "X", "url": "https://openjr.org", "badge_url": badge},
    )
    assert r.status_code == 422
    assert r.json()["detail"]["errors"][0]["field"] == "badge_url"


@pytest.mark.parametrize(
    "url", ["javascript:alert(1)", "/relative/path", "doaj.org", "ftp://doaj.org"]
)
async def test_indexer_needs_a_web_address(client, world, url):
    r = await client.post(
        f"/journals/{world.journal.id}/indexers", json={"name": "DOAJ", "url": url}
    )
    assert r.status_code == 422
    assert r.json()["detail"]["errors"][0]["field"] == "url"


async def test_indexer_logo_must_be_an_indexer_logo_of_this_journal(client, world):
    base = f"/journals/{world.journal.id}/indexers"
    photo = (await _upload(client, world.journal, "BOARD_PHOTO", _png())).json()
    world.current = world.other_manager
    theirs = (await _upload(client, world.other, "INDEXER_LOGO", _png())).json()
    world.current = world.manager
    for asset in (photo, theirs):
        r = await client.post(
            base,
            json={
                "name": "DOAJ",
                "url": "https://doaj.org",
                "logo_asset_id": asset["id"],
            },
        )
        assert r.status_code == 422


async def test_replacing_or_removing_an_indexer_deletes_its_logo(client, world, store):
    _, deleted = store
    base = f"/journals/{world.journal.id}/indexers"
    old = (await _upload(client, world.journal, "INDEXER_LOGO", _png())).json()
    new = (await _upload(client, world.journal, "INDEXER_LOGO", _png())).json()
    entry = (
        await client.post(
            base,
            json={
                "name": "DOAJ",
                "url": "https://doaj.org",
                "logo_asset_id": old["id"],
            },
        )
    ).json()["indexers"][0]
    r = await client.put(
        f"{base}/{entry['id']}",
        json={"name": "DOAJ", "url": "https://doaj.org", "logo_asset_id": new["id"]},
    )
    assert r.json()["indexers"][0]["logo"]["url"] == new["url"]
    assert len(deleted) == 1
    r = await client.delete(f"{base}/{entry['id']}")
    assert r.status_code == 200 and r.json()["indexers"] == []
    assert len(deleted) == 2


async def test_indexers_are_capped(client, world, monkeypatch):
    from app.journal_setup import site

    monkeypatch.setattr(site, "MAX_INDEXERS", 1)
    base = f"/journals/{world.journal.id}/indexers"
    body = {"name": "DOAJ", "url": "https://doaj.org"}
    assert (await client.post(base, json=body)).status_code == 201
    assert (await client.post(base, json=body)).status_code == 422


async def test_editor_cannot_change_indexers(client, world):
    world.current = world.editor
    r = await client.post(
        f"/journals/{world.journal.id}/indexers",
        json={"name": "DOAJ", "url": "https://doaj.org"},
    )
    assert r.status_code == 403


async def test_indexer_of_another_journal_is_not_found(client, world):
    world.current = world.other_manager
    theirs = (
        await client.post(
            f"/journals/{world.other.id}/indexers",
            json={"name": "DOAJ", "url": "https://doaj.org"},
        )
    ).json()["indexers"][0]
    world.current = world.manager
    r = await client.delete(f"/journals/{world.journal.id}/indexers/{theirs['id']}")
    assert r.status_code == 404
