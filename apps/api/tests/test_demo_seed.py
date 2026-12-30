"""
The demo seeder (docs/design/demo-mode.md §4, §5.4; tasks/demo-mode DM4):
idempotent, every role finds something through the real endpoints, and the
reset wipes everything but brings the same demo ids back. Real database
(create_all); storage is faked.
"""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.cli import seed_demo
from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_redis
from app.core.secrets import decrypt_secret
from app.core.security import create_access_token
from app.demo import seed as demo_seed
from app.demo.accounts import ACCOUNTS, DEMO_JOURNAL_ID
from app.main import create_app
from app.models import JournalMembership, User
from app.models.ai_run import AIRun
from app.models.journal import Journal
from app.models.journal_site import JournalAsset
from app.models.manuscript import Manuscript
from app.models.pool import ConnectionStatus, JournalPoolConnection, PoolSettings
from app.models.publishing import Article
from app.services.storage_service import StorageService
from app.workers import demo_tasks

from . import test_demo_login as _dl

redis = _dl.redis

MANAGER = ACCOUNTS["journal_manager"].user_id
RESEARCHER = ACCOUNTS["user"].user_id


class FakeS3:
    def __init__(self, objects):
        self.objects = objects

    def get_paginator(self, name):
        objects = self.objects

        class Pages:
            def paginate(self, **kw):
                yield {"Contents": [{"Key": k} for k in list(objects)]}

        return Pages()

    def delete_objects(self, **kw):
        for o in kw["Delete"]["Objects"]:
            self.objects.pop(o["Key"], None)


class FakeStorage:
    bucket = "demo"

    def __init__(self):
        self.objects = {}
        self.client = FakeS3(self.objects)

    def upload(self, key, file_obj, content_type):
        self.objects[key] = file_obj.read()
        return key

    def open_object(self, key):
        data = self.objects[key]
        return iter([data]), len(data)


@pytest.fixture
def storage(monkeypatch):
    s = FakeStorage()
    monkeypatch.setattr(StorageService, "open_object", lambda self, k: s.open_object(k))
    return s


@pytest.fixture
async def seeded(db_session, storage):
    assert await demo_seed.seed(db_session, storage) is True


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


def _as(user_id):
    return {"access_token": create_access_token(str(user_id))}


async def _count(db, model):
    return await db.scalar(select(func.count()).select_from(model))


async def _counts(db):
    return [
        await _count(db, m)
        for m in (User, JournalMembership, Journal, Manuscript, Article, AIRun)
    ]


# ── Idempotent ─────────────────────────────────────────────────────────────


async def test_seeding_twice_adds_nothing(db_session, storage, seeded):
    first = await _counts(db_session)
    files = len(storage.objects)

    assert await demo_seed.seed(db_session, storage) is False

    assert await _counts(db_session) == first
    assert len(storage.objects) == files
    # users, roles, journals, manuscripts, articles, AI runs
    assert first == [4, 6, 1, 3, 2, 1]


async def test_the_demo_accounts_have_their_roles(db_session, seeded):
    rows = (
        await db_session.execute(
            select(JournalMembership.user_id, JournalMembership.role)
        )
    ).all()
    roles = {(u, r.value) for u, r in rows}
    assert (ACCOUNTS["admin"].user_id, "SUPER_ADMIN") in roles
    assert {(MANAGER, "JOURNAL_MANAGER"), (MANAGER, "EDITOR_IN_CHIEF")} <= roles
    assert {(RESEARCHER, "AUTHOR"), (RESEARCHER, "REVIEWER")} <= roles
    user = await db_session.get(User, RESEARCHER)
    assert user.is_verified and user.is_active


# ── Something on every screen ─────────────────────────────────────────────


async def test_the_researcher_sees_submissions_and_a_review(ac, seeded):
    mine = (await ac.get("/me/submissions", cookies=_as(RESEARCHER))).json()
    assert sorted(r["editorial_state"] for r in mine) == ["ACCEPTED", "DESK_REVIEW"]

    for row in mine:  # each opens
        r = await ac.get(f"/me/submissions/{row['id']}", cookies=_as(RESEARCHER))
        assert r.status_code == 200, r.text

    reviews = await ac.get("/reviews/assignments", cookies=_as(RESEARCHER))
    assert reviews.status_code == 200, reviews.text
    assert len(reviews.json()) == 1
    one = reviews.json()[0]
    portal = await ac.get(f"/reviews/assignments/{one['id']}", cookies=_as(RESEARCHER))
    assert portal.status_code == 200, portal.text


async def test_the_manager_sees_the_queue_production_and_the_ai_check(ac, seeded):
    queue = await ac.get(f"/journals/{DEMO_JOURNAL_ID}/queue", cookies=_as(MANAGER))
    assert queue.status_code == 200, queue.text
    assert "DESK_REVIEW" in queue.text and "UNDER_REVIEW" in queue.text

    production = await ac.get(
        f"/journals/{DEMO_JOURNAL_ID}/production-queue", cookies=_as(MANAGER)
    )
    assert production.status_code == 200, production.text
    assert len(production.json()["items"]) == 1

    desk = next(
        r
        for r in (
            await ac.get(
                f"/journals/{DEMO_JOURNAL_ID}/submissions", cookies=_as(MANAGER)
            )
        ).json()["items"]
        if r["editorial_state"] == "DESK_REVIEW"
    )
    check = await ac.get(
        f"/manuscripts/{desk['id']}/submission-check", cookies=_as(MANAGER)
    )
    assert check.status_code == 200, check.text
    assert check.json()["status"] == "SUCCEEDED"
    assert len(check.json()["flags"]) == 3


async def test_readers_see_the_published_issue_and_pdf(ac, seeded):
    journal = await ac.get("/public/journals/jos")
    assert journal.status_code == 200, journal.text
    issues = (await ac.get("/public/journals/jos/issues")).json()
    assert len(issues) == 1
    toc = (await ac.get(f"/public/journals/jos/issues/{issues[0]['id']}")).json()
    articles = [a for s in toc.get("sections", [toc]) for a in s.get("articles", [])]
    assert len(articles) == 2
    pdf = await ac.get(f"/public/journals/jos/articles/{articles[0]['id']}/pdf")
    assert pdf.status_code == 200, pdf.text
    assert pdf.content.startswith(b"%PDF")


async def test_the_sample_journal_shows_its_logo_and_cover(ac, seeded):
    site = (await ac.get("/public/journals/jos")).json()["site"]
    assert site["template"] == "COVER"
    for name in ("logo", "cover"):
        image = await ac.get(site[name]["url"])
        assert image.status_code == 200, image.text
        assert image.headers["content-type"] == "image/webp"


async def test_each_demo_role_signs_in_after_seeding(ac, seeded, monkeypatch):
    monkeypatch.setattr(settings, "feature_demo_mode", True)
    for role in ACCOUNTS:
        ac.cookies.clear()
        r = await ac.post("/auth/demo/login", json={"role": role})
        assert r.status_code == 200, (role, r.text)


# ── Reset ──────────────────────────────────────────────────────────────────


async def test_wipe_and_reseed_keeps_the_demo_ids(db_session, storage, seeded):
    db_session.add(
        User(email="visitor@example.org", hashed_password="x", full_name="V")
    )
    await db_session.commit()
    storage.objects["journals/x/uploaded-by-a-visitor"] = b"junk"
    images = set(await db_session.scalars(select(JournalAsset.id)))

    await demo_seed.wipe(db_session, storage)
    db_session.expunge_all()
    assert await _count(db_session, User) == 0
    assert storage.objects == {}

    assert await demo_seed.seed(db_session, storage) is True
    assert await db_session.get(User, RESEARCHER) is not None
    assert await db_session.get(Journal, DEMO_JOURNAL_ID) is not None
    assert len(images) == 2
    assert set(await db_session.scalars(select(JournalAsset.id))) == images
    assert (
        await db_session.scalar(
            select(func.count()).where(User.email == "visitor@example.org")
        )
        == 0
    )


# ── The reviewer pool connection ───────────────────────────────────────────


@pytest.fixture
def demo_arn(monkeypatch):
    monkeypatch.setattr(settings, "feature_reviewer_pool", True)
    monkeypatch.setattr(settings, "demo_arn_base_url", "https://arn.example.org/")
    monkeypatch.setattr(settings, "demo_arn_key", "arnk_first0123456")
    monkeypatch.setattr(settings, "demo_arn_webhook_secret", "whsec_first0123456")


async def test_the_seed_connects_the_sample_journal_from_the_env(
    db_session, storage, demo_arn, monkeypatch
):
    await demo_seed.seed(db_session, storage)
    assert (await db_session.get(PoolSettings, 1)).arn_base_url == (
        "https://arn.example.org"
    )
    connection = await db_session.get(JournalPoolConnection, DEMO_JOURNAL_ID)
    assert connection.status == ConnectionStatus.CONNECTED.value
    assert decrypt_secret(connection.key_encrypted) == "arnk_first0123456"

    # A key rotated in the environment takes effect on the next deploy
    monkeypatch.setattr(settings, "demo_arn_key", "arnk_second123456")
    await demo_seed.seed(db_session, storage)
    await db_session.refresh(connection)
    assert decrypt_secret(connection.key_encrypted) == "arnk_second123456"


async def test_without_the_env_the_pool_stays_unconnected(
    db_session, storage, monkeypatch, capsys
):
    monkeypatch.setattr(settings, "feature_reviewer_pool", True)
    await demo_seed.seed(db_session, storage)
    assert await db_session.get(PoolSettings, 1) is None
    assert await db_session.get(JournalPoolConnection, DEMO_JOURNAL_ID) is None
    assert "DEMO_ARN_KEY" in capsys.readouterr().out


# ── The off switch ─────────────────────────────────────────────────────────


def test_the_cli_does_nothing_without_demo_mode(capsys):
    assert settings.feature_demo_mode is False
    assert seed_demo.main([]) == 0
    assert "nothing to seed" in capsys.readouterr().out


def test_the_cli_refuses_reset_without_demo_mode(capsys):
    assert seed_demo.main(["--reset"]) == 1
    assert "Refused" in capsys.readouterr().err


async def test_run_is_a_no_op_without_demo_mode():
    assert await demo_seed.run(reset=True) is None


def test_the_nightly_reset_skips_unless_both_flags_are_on(monkeypatch):
    assert demo_tasks.nightly_reset.run() == "skipped"
    monkeypatch.setattr(settings, "feature_demo_mode", True)
    assert demo_tasks.nightly_reset.run() == "skipped"  # demo_auto_reset still off


def test_the_nightly_reset_is_scheduled():
    from app.workers.celery_app import celery_app

    entry = celery_app.conf.beat_schedule["demo-nightly-reset"]
    assert entry["task"] == "app.workers.demo_tasks.nightly_reset"
