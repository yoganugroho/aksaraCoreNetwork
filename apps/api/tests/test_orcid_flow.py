"""
ORCID linking (SPEC-identity R4; tasks I6, I7): the state check, linking and
unlinking, and the feature flag. ORCID is not a way to sign in. Real routers and database
(create_all); Redis is faked and ORCID's code exchange is replaced by a
recorder, so nothing reaches orcid.org.
"""

import json
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_redis
from app.core.security import hash_password
from app.identity import orcid
from app.main import create_app
from app.models import User

WEB = "http://web.test"
IDENT = orcid.OrcidIdentity("0000-0002-1825-0097", "Josiah Carberry")


class FakeRedis:
    def __init__(self):
        self.store = {}
        self.ttl = {}

    async def set(self, key, value, ex=None, nx=False):
        if nx and key in self.store:
            return None
        self.store[key] = value
        self.ttl[key] = ex
        return True

    async def get(self, key):
        return self.store.get(key)

    async def getdel(self, key):
        return self.store.pop(key, None)

    async def delete(self, *keys):
        return sum(self.store.pop(k, None) is not None for k in keys)


@pytest.fixture
def redis():
    return FakeRedis()


class Exchanges(list):
    """Codes sent to ORCID; `answer` is what the exchange returns or raises."""

    answer: object = IDENT


@pytest.fixture
def exchanged(monkeypatch):
    calls = Exchanges()

    async def fake(code, **kw):
        calls.append(code)
        if isinstance(calls.answer, Exception):
            raise calls.answer
        return calls.answer

    monkeypatch.setattr(orcid, "exchange_code", fake)
    return calls


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "feature_orcid_auth", True)
    monkeypatch.setattr(settings, "public_web_url", WEB)
    monkeypatch.setattr(settings, "orcid_client_id", "APP-TEST123")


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


async def _user(db, orcid_id=None, active=True, email="josiah@example.org"):
    user = User(
        email=email,
        hashed_password=hash_password("Passw0rdGood"),
        full_name="Josiah",
        orcid_id=orcid_id,
        is_active=active,
    )
    db.add(user)
    await db.commit()
    return user


@pytest.fixture
async def josiah(db_session):
    return await _user(db_session)


def _signed_in(user):
    from app.core.security import create_access_token

    return {"access_token": create_access_token(str(user.id))}


async def _start(ac, user):
    """A signed-in GET /login; returns (state, state cookie, response). Clears
    the jar so each test decides which cookies the callback carries."""
    r = await ac.get("/auth/orcid/login", cookies=_signed_in(user))
    assert r.status_code == 302, r.text
    state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
    cookie = r.cookies.get("orcid_state")
    ac.cookies.clear()
    return state, cookie, r


async def _callback(ac, params, cookie=None, user=None):
    cookies = {"orcid_state": cookie} if cookie else {}
    if user:
        cookies |= _signed_in(user)
    return await ac.get("/auth/orcid/callback", params=params, cookies=cookies)


def _failed(r):
    assert r.status_code == 302, r.text
    assert r.headers["location"] == f"{WEB}/dashboard/settings?orcid=failed"
    assert "access_token" not in r.cookies and "refresh_token" not in r.cookies


async def _orcid_of(db, user):
    await db.refresh(user)
    return user.orcid_id


# ── The flag ──────────────────────────────────────────────────────────────


async def test_flag_off_hides_every_route_but_enabled(ac, josiah):
    assert settings.feature_orcid_auth is False
    for path in ("/auth/orcid/login", "/auth/orcid/callback"):
        assert (await ac.get(path)).status_code == 404, path
    r = await ac.delete("/auth/orcid", cookies=_signed_in(josiah))
    assert r.status_code == 404
    assert (await ac.get("/auth/orcid/enabled")).json() == {"enabled": False}


async def test_enabled_says_so(ac, enabled):
    assert (await ac.get("/auth/orcid/enabled")).json() == {"enabled": True}


async def test_orcid_is_not_a_way_to_sign_in(ac, enabled, josiah):
    """Sign-in with ORCID was dropped: no pending route, no session minted."""
    assert (await ac.get("/auth/orcid/pending")).status_code == 404
    r = await ac.get("/auth/orcid/login", params={"intent": "login"})
    _failed(r)  # signed out: nothing to link to


# ── Linking starts with a state ───────────────────────────────────────────


async def test_link_stores_a_state_and_redirects_to_orcid(ac, enabled, redis, josiah):
    state, cookie, r = await _start(ac, josiah)
    url = urlsplit(r.headers["location"])
    assert (url.netloc, url.path) == ("sandbox.orcid.org", "/oauth/authorize")
    assert len(state) >= 43  # 32 random bytes, url-safe base64
    assert cookie == state

    key = f"orcid:state:{state}"
    assert json.loads(redis.store[key]) == {"user_id": str(josiah.id)}
    assert redis.ttl[key] == 600

    set_cookie = r.headers["set-cookie"].lower()
    for part in (
        "orcid_state=",
        "httponly",
        "samesite=lax",
        "path=/auth/orcid",
        "max-age=600",
    ):
        assert part in set_cookie, part


async def test_two_starts_get_different_states(ac, enabled, josiah):
    a, _, _ = await _start(ac, josiah)
    b, _, _ = await _start(ac, josiah)
    assert a != b


async def test_link_needs_a_signed_in_user(ac, enabled, redis, exchanged):
    _failed(await ac.get("/auth/orcid/login"))
    assert redis.store == {}


async def test_start_is_rate_limited_per_ip(ac, enabled, josiah):
    """10 per minute per IP (decided 2026-11-12): each call stores a state."""
    cookies = _signed_in(josiah)
    codes = [
        (await ac.get("/auth/orcid/login", cookies=cookies)).status_code
        for _ in range(11)
    ]
    assert codes == [302] * 10 + [429]


# ── A valid callback links ────────────────────────────────────────────────


async def test_link_sets_the_id_on_the_signed_in_user(
    ac, enabled, db_session, exchanged, josiah
):
    state, cookie, _ = await _start(ac, josiah)

    r = await _callback(ac, {"state": state, "code": "Q70Y3A"}, cookie, josiah)

    assert r.headers["location"] == f"{WEB}/dashboard/settings?orcid=linked"
    assert exchanged == ["Q70Y3A"]
    assert await _orcid_of(db_session, josiah) == IDENT.orcid_id
    assert "access_token" not in r.cookies  # no new session


async def test_the_state_cookie_is_cleared_after_a_callback(
    ac, enabled, exchanged, josiah
):
    state, cookie, _ = await _start(ac, josiah)
    r = await _callback(ac, {"state": state, "code": "c"}, cookie, josiah)
    cleared = [
        c for c in r.headers.get_list("set-cookie") if c.startswith("orcid_state=")
    ]
    assert cleared and (
        "max-age=0" in cleared[0].lower() or "expires=" in cleared[0].lower()
    )


# ── Every bad callback changes nothing (criterion 6) ──────────────────────


async def test_no_state_cookie(ac, enabled, exchanged, josiah):
    state, _, _ = await _start(ac, josiah)
    _failed(await _callback(ac, {"state": state, "code": "c"}, user=josiah))
    assert exchanged == []


async def test_a_mismatched_state_cookie(ac, enabled, exchanged, josiah):
    state, _, _ = await _start(ac, josiah)
    other, _, _ = await _start(ac, josiah)
    _failed(await _callback(ac, {"state": state, "code": "c"}, other, josiah))
    assert exchanged == []


async def test_a_tampered_state_query(ac, enabled, exchanged, josiah):
    state, cookie, _ = await _start(ac, josiah)
    _failed(await _callback(ac, {"state": state + "x", "code": "c"}, cookie, josiah))
    assert exchanged == []


async def test_no_state_at_all(ac, enabled, exchanged, josiah):
    _failed(await _callback(ac, {"code": "c"}, user=josiah))
    assert exchanged == []


async def test_a_state_not_in_redis(ac, enabled, redis, exchanged, josiah):
    """Expired after 10 minutes, or never issued here."""
    state, cookie, _ = await _start(ac, josiah)
    redis.store.clear()
    _failed(await _callback(ac, {"state": state, "code": "c"}, cookie, josiah))
    assert exchanged == []


async def test_a_state_works_once(ac, enabled, exchanged, josiah):
    state, cookie, _ = await _start(ac, josiah)
    first = await _callback(ac, {"state": state, "code": "c"}, cookie, josiah)
    assert first.headers["location"] == f"{WEB}/dashboard/settings?orcid=linked"
    ac.cookies.clear()
    _failed(await _callback(ac, {"state": state, "code": "c"}, cookie, josiah))
    assert exchanged == ["c"]


async def test_an_orcid_error_parameter(ac, enabled, exchanged, josiah):
    state, cookie, _ = await _start(ac, josiah)
    params = {"state": state, "error": "access_denied", "code": "c"}
    _failed(await _callback(ac, params, cookie, josiah))
    assert exchanged == []


async def test_no_code(ac, enabled, exchanged, josiah):
    state, cookie, _ = await _start(ac, josiah)
    _failed(await _callback(ac, {"state": state}, cookie, josiah))
    assert exchanged == []


async def test_a_failed_exchange(ac, enabled, db_session, exchanged, josiah):
    exchanged.answer = orcid.OrcidError("ORCID token request returned 400")
    state, cookie, _ = await _start(ac, josiah)
    _failed(await _callback(ac, {"state": state, "code": "c"}, cookie, josiah))
    assert await _orcid_of(db_session, josiah) is None


async def test_link_callback_must_come_from_the_same_user(
    ac, enabled, db_session, exchanged, josiah
):
    other = await _user(db_session, email="other@example.org")
    for caller in (other, None):
        state, cookie, _ = await _start(ac, josiah)
        _failed(await _callback(ac, {"state": state, "code": "c"}, cookie, caller))
    assert await _orcid_of(db_session, josiah) is None
    assert await _orcid_of(db_session, other) is None
    assert exchanged == []  # refused before the code is used


async def test_link_refuses_an_id_another_account_holds(
    ac, enabled, db_session, exchanged, josiah
):
    holder = await _user(
        db_session, orcid_id=IDENT.orcid_id, email="holder@example.org"
    )
    state, cookie, _ = await _start(ac, josiah)

    r = await _callback(ac, {"state": state, "code": "c"}, cookie, josiah)

    assert r.headers["location"] == f"{WEB}/dashboard/settings?orcid=taken"
    assert await _orcid_of(db_session, josiah) is None
    assert await _orcid_of(db_session, holder) == IDENT.orcid_id


async def test_link_race_caught_by_the_unique_index(
    ac, enabled, db_session, exchanged, monkeypatch, josiah
):
    from app.repositories.user_repository import UserRepository

    await _user(db_session, orcid_id=IDENT.orcid_id, email="holder@example.org")

    async def not_found(self, orcid_id):  # the holder links between check and write
        return None

    monkeypatch.setattr(UserRepository, "get_by_orcid", not_found)
    state, cookie, _ = await _start(ac, josiah)

    r = await _callback(ac, {"state": state, "code": "c"}, cookie, josiah)

    assert r.headers["location"] == f"{WEB}/dashboard/settings?orcid=taken"
    assert await _orcid_of(db_session, josiah) is None


async def test_unlink(ac, enabled, db_session):
    user = await _user(db_session, orcid_id=IDENT.orcid_id)
    r = await ac.delete("/auth/orcid", cookies=_signed_in(user))
    assert r.status_code == 204
    assert await _orcid_of(db_session, user) is None
    assert (await ac.delete("/auth/orcid")).status_code == 401


def test_no_route_accepts_an_orcid_id_as_input():
    """orcid_id is only ever set by a completed callback (SPEC-identity R4)."""
    schema = create_app().openapi()
    components = schema.get("components", {}).get("schemas", {})

    def fields(node, seen=()):
        if isinstance(node, dict):
            ref = node.get("$ref")
            if ref and ref not in seen:
                yield from fields(components[ref.rsplit("/", 1)[1]], (*seen, ref))
            for key, value in node.get("properties", {}).items():
                yield key
                yield from fields(value, seen)
            for value in node.values():
                if isinstance(value, (dict, list)):
                    yield from fields(value, seen)
        elif isinstance(node, list):
            for item in node:
                yield from fields(item, seen)

    for path, ops in schema["paths"].items():
        for method, op in ops.items():
            params = [p["name"] for p in op.get("parameters", [])]
            body = list(fields(op.get("requestBody", {})))
            names = {n.lower().replace("-", "_") for n in params + body}
            assert not names & {"orcid_id", "orcid"}, (method, path)
