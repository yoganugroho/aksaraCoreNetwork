"""
ROR lookup (SPEC-submissions decision 3; task S9). The ROR API is replaced by
an httpx.MockTransport and Redis by a dict, so no real call is made.
"""

import json
import uuid
from types import SimpleNamespace

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.core.dependencies import get_current_user, get_redis
from app.main import create_app
from app.routers.submissions import ror_transport
from app.submissions import ror

ITEM = {
    "id": "https://ror.org/05dxps055",
    "names": [
        {"value": "Caltech", "types": ["acronym"]},
        {
            "value": "California Institute of Technology",
            "types": ["ror_display", "label"],
        },
    ],
    "locations": [
        {"geonames_details": {"country_name": "United States", "country_code": "US"}}
    ],
}


class FakeRedis:
    def __init__(self):
        self.store, self.ttl = {}, {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key], self.ttl[key] = value, ex


class Ror:
    """Records requests; `answer(request)` gives the response or raises."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.answer = lambda req: httpx.Response(200, json={"items": [ITEM]})

    def transport(self):
        def handle(req):
            self.requests.append(req)
            return self.answer(req)

        return httpx.MockTransport(handle)


@pytest.fixture
def fake():
    return Ror()


@pytest.fixture
def redis():
    return FakeRedis()


def _client(fake, redis, signed_in=True):
    app = create_app()
    app.dependency_overrides[get_redis] = lambda: redis
    app.dependency_overrides[ror_transport] = fake.transport
    if signed_in:
        user = SimpleNamespace(id=uuid.uuid4(), is_active=True)
        app.dependency_overrides[get_current_user] = lambda: user
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_returns_id_name_country_and_sends_only_q(fake, redis):
    async with _client(fake, redis) as c:
        r = await c.get("/ror/organizations", params={"q": "caltech"})
    assert r.status_code == 200
    assert r.json() == [
        {
            "id": "05dxps055",
            "name": "California Institute of Technology",
            "country": "United States",
        }
    ]
    (req,) = fake.requests
    assert str(req.url).startswith(settings.ror_api_url + "?")
    assert dict(req.url.params) == {"query": "caltech"}
    assert "cookie" not in req.headers and "authorization" not in req.headers


async def test_signed_out_is_401(fake, redis):
    async with _client(fake, redis, signed_in=False) as c:
        r = await c.get("/ror/organizations", params={"q": "caltech"})
    assert r.status_code == 401
    assert fake.requests == []


@pytest.mark.parametrize(
    "answer",
    [
        lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("slow", request=req)),
        lambda req: (_ for _ in ()).throw(httpx.ConnectError("down", request=req)),
        lambda req: httpx.Response(500),
        lambda req: httpx.Response(429),
        lambda req: httpx.Response(200, content=b"not json"),
    ],
    ids=["timeout", "connect-error", "500", "429", "bad-json"],
)
async def test_failure_returns_empty_list_and_is_not_cached(fake, redis, answer):
    fake.answer = answer
    async with _client(fake, redis) as c:
        r = await c.get("/ror/organizations", params={"q": "caltech"})
    assert r.status_code == 200
    assert r.json() == []
    assert redis.store == {}


async def test_results_cached_for_a_day(fake, redis):
    async with _client(fake, redis) as c:
        first = await c.get("/ror/organizations", params={"q": "Caltech"})
        second = await c.get("/ror/organizations", params={"q": "  caltech "})
    assert first.json() == second.json()
    assert len(fake.requests) == 1
    (key,) = redis.store
    assert redis.ttl[key] == 86400


async def test_short_query_makes_no_call(fake, redis):
    async with _client(fake, redis) as c:
        r = await c.get("/ror/organizations", params={"q": " a "})
    assert r.json() == []
    assert fake.requests == []


async def test_rate_limited(fake, redis):
    async with _client(fake, redis) as c:
        codes = [
            (await c.get("/ror/organizations", params={"q": f"org {i}"})).status_code
            for i in range(61)
        ]
    assert codes[:60] == [200] * 60
    assert codes[60] == 429


def test_parse_drops_bad_entries():
    body = {
        "items": [
            ITEM,
            {
                "id": "https://ror.org/nope",
                "names": [{"value": "Bad id", "types": ["ror_display"]}],
            },
            {"id": "https://ror.org/05dxps055", "names": []},
            "junk",
            {"id": "https://ror.org/05dxps055", "names": [{"value": "No place"}]},
        ]
    }
    assert ror._parse(body) == [
        {
            "id": "05dxps055",
            "name": "California Institute of Technology",
            "country": "United States",
        },
        {"id": "05dxps055", "name": "No place", "country": None},
    ]
    assert ror._parse({"items": None}) == []
    assert ror._parse([]) == []
    json.dumps(ror._parse(body))  # cacheable
