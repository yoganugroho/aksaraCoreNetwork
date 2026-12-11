"""
Download my data and delete my account (SPEC-identity R5), against the
create_all test database. Storage and Redis are stubbed.
"""

from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.database import get_db
from app.core.dependencies import get_current_user, get_redis
from app.core.security import hash_password
from app.main import create_app
from app.models.ai_provider_config import AIProviderConfig
from app.models.ai_run import AIRun, AIRunStatus, Audience
from app.models.domain_event import ActorType
from app.models.file import File, FileStage
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.notification import EmailStatus, Notification
from app.models.review import Review
from app.models.review_assignment import ReviewAssignment
from app.models.review_round import ReviewRound
from app.models.reviewer_knowledge_base import ReviewerKnowledgeBase
from app.models.reviewer_memory import ReviewerMemory
from app.models.user import User
from app.routers import auth as auth_router

PASSWORD = "Password123"


class FakeRedis:
    def __init__(self):
        self.keys = {}

    async def set(self, key, value, nx=False, ex=None):
        if nx and key in self.keys:
            return None
        self.keys[key] = value
        return True


class World:
    pass


def _run(requester_id, audience, journal_id):
    return AIRun(
        assistant="TEST",
        audience=audience,
        requester_type=ActorType.USER,
        requester_id=requester_id,
        journal_id=journal_id,
        status=AIRunStatus.SUCCEEDED,
        output="AI text",
    )


@pytest.fixture
async def world(db_session):
    w = World()
    w.db = db_session
    w.me = User(
        email="me@example.org",
        hashed_password=hash_password(PASSWORD),
        full_name="Mia Author",
        orcid_id="0000-0002-1825-0097",
        affiliation="Field Station",
        expertise_keywords=["ecology"],
    )
    w.other = User(email="other@example.org", hashed_password="x", full_name="Oli")
    w.journal = Journal(name="Journal of Ecology", short_name="eco")
    db_session.add_all([w.me, w.other, w.journal])
    await db_session.flush()

    # A personal manuscript with its file, and a journal submission
    w.personal = Manuscript(
        owner_id=w.me.id, file_path="p.pdf", original_filename="mine.pdf"
    )
    w.submitted = Manuscript(
        owner_id=w.me.id,
        journal_id=w.journal.id,
        editorial_state="UNDER_REVIEW",
        number=1,
        title="Beetles",
        file_path="",
        original_filename="",
    )
    w.others = Manuscript(
        owner_id=w.other.id,
        journal_id=w.journal.id,
        editorial_state="UNDER_REVIEW",
        number=2,
        title="Moths",
        file_path="",
        original_filename="",
    )
    db_session.add_all([w.personal, w.submitted, w.others])
    await db_session.flush()
    versions = [
        ManuscriptVersion(manuscript_id=m.id, number=1)
        for m in (w.personal, w.submitted, w.others)
    ]
    db_session.add_all(versions)
    await db_session.flush()
    db_session.add_all(
        [
            File(
                manuscript_id=w.personal.id,
                version_id=versions[0].id,
                stage=FileStage.SUBMISSION,
                storage_key="personal/key.pdf",
                original_filename="mine.pdf",
                uploaded_by=w.me.id,
            ),
            File(
                manuscript_id=w.submitted.id,
                version_id=versions[1].id,
                stage=FileStage.SUBMISSION,
                storage_key="journal/key.pdf",
                original_filename="beetles.pdf",
                uploaded_by=w.me.id,
            ),
        ]
    )
    # A review the user wrote of someone else's submission
    rnd = ReviewRound(
        manuscript_id=w.others.id,
        version_id=versions[2].id,
        number=1,
        blind_mode="SINGLE_BLIND",
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    db_session.add(rnd)
    await db_session.flush()
    assignment = ReviewAssignment(
        round_id=rnd.id,
        invited_email="me@example.org",
        invited_name="Mia Author",
        status="SUBMITTED",
        user_id=w.me.id,
        invited_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    db_session.add(assignment)
    await db_session.flush()
    w.review = Review(
        assignment_id=assignment.id,
        recommendation="MINOR_REVISION",
        comments_to_author="Nice moths.",
        answers={},
    )
    db_session.add_all(
        [
            w.review,
            ReviewerKnowledgeBase(owner_id=w.me.id, original_filename="kb.pdf"),
            ReviewerMemory(reviewer_id=w.me.id, pattern_value="terse"),
            AIProviderConfig(
                owner_id=w.me.id,
                provider="openai",
                encrypted_api_key="ENCRYPTED-SECRET",
                preferred_model="gpt-x",
            ),
            Notification(
                user_id=w.me.id,
                recipient_email="me@example.org",
                type="test",
                subject="Hello",
                body_text="Body",
                email_status=EmailStatus.SENT,
            ),
            JournalMembership(
                user_id=w.me.id, journal_id=w.journal.id, role=RoleEnum.JOURNAL_MANAGER
            ),
            _run(w.me.id, Audience.OWNER, None),
            _run(w.me.id, Audience.AUTHOR, w.journal.id),
        ]
    )
    await db_session.commit()
    return w


@pytest.fixture
async def client(world, db_session, monkeypatch):
    app = create_app()

    async def _db():
        yield db_session

    redis = FakeRedis()
    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: world.me
    app.dependency_overrides[get_redis] = lambda: redis

    world.deleted_keys = []

    class FakeStorage:
        def delete_file(self, key):
            world.deleted_keys.append(key)

    monkeypatch.setattr(auth_router, "StorageService", FakeStorage)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _add_second_manager(w):
    w.db.add(
        JournalMembership(
            user_id=w.other.id,
            journal_id=w.journal.id,
            role=RoleEnum.JOURNAL_MANAGER,
        )
    )
    await w.db.commit()


async def _count(db, model, *where):
    return await db.scalar(select(func.count()).select_from(model).where(*where))


# ── Export ─────────────────────────────────────────────────────────────────


async def test_export_has_every_part_and_no_key(client, world):
    r = await client.get("/auth/me/export")
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert data["profile"]["email"] == "me@example.org"
    assert data["memberships"] == [
        {
            "journal": "eco",
            "role": "JOURNAL_MANAGER",
            "since": data["memberships"][0]["since"],
        }
    ]
    by_journal = {m["journal"]: m for m in data["manuscripts"]}
    assert set(by_journal) == {None, "eco"}  # not the other person's
    assert by_journal["eco"]["files"][0]["link"].startswith("/files/")
    assert data["reviews"][0]["comments_to_author"] == "Nice moths."
    assert data["notifications"][0]["subject"] == "Hello"
    assert data["ai_provider_configs"][0]["preferred_model"] == "gpt-x"
    assert "ENCRYPTED-SECRET" not in r.text
    assert "encrypted_api_key" not in r.text


async def test_export_once_an_hour(client):
    assert (await client.get("/auth/me/export")).status_code == 200
    r = await client.get("/auth/me/export")
    assert r.status_code == 429
    assert r.json()["detail"]["type"].endswith("/export-limit")


# ── Delete ─────────────────────────────────────────────────────────────────


async def test_delete_needs_the_password(client, world):
    await _add_second_manager(world)
    r = await client.request("DELETE", "/auth/me", json={"password": "Wrong1234"})
    assert r.status_code == 403
    await world.db.refresh(world.me)
    assert world.me.is_active is True


async def test_the_last_manager_cannot_delete(client, world):
    r = await client.request("DELETE", "/auth/me", json={"password": PASSWORD})
    assert r.status_code == 409
    assert "Journal of Ecology" in r.json()["detail"]["detail"]
    await world.db.refresh(world.me)
    assert world.me.is_active is True


async def test_delete_removes_personal_data_and_anonymises(client, world):
    await _add_second_manager(world)
    me_id, db = world.me.id, world.db
    personal, submitted, review = world.personal.id, world.submitted.id, world.review.id
    r = await client.request("DELETE", "/auth/me", json={"password": PASSWORD})
    assert r.status_code == 204
    assert any(c.startswith("access_token=") for c in r.headers.get_list("set-cookie"))

    db.expire_all()
    # Personal-mode data is gone, its stored file too
    assert await db.get(Manuscript, personal) is None
    assert world.deleted_keys == ["personal/key.pdf"]
    assert (
        await _count(db, ReviewerKnowledgeBase, ReviewerKnowledgeBase.owner_id == me_id)
        == 0
    )
    assert await _count(db, ReviewerMemory, ReviewerMemory.reviewer_id == me_id) == 0
    assert await _count(db, AIProviderConfig, AIProviderConfig.owner_id == me_id) == 0
    assert await _count(db, Notification, Notification.user_id == me_id) == 0
    assert await _count(db, AIRun, AIRun.audience == Audience.OWNER) == 0
    # What others rely on stays
    assert await _count(db, AIRun, AIRun.audience == Audience.AUTHOR) == 1
    assert await db.get(Manuscript, submitted) is not None
    assert await db.get(Review, review) is not None
    assert await _count(db, File, File.storage_key == "journal/key.pdf") == 1

    me = await db.get(User, me_id)
    assert me.full_name == "Deleted user"
    assert me.email.endswith("@deleted.example.org")
    assert me.orcid_id is None and me.affiliation is None
    assert me.expertise_keywords == []
    assert me.is_active is False
    assert me.tokens_valid_after is not None


async def test_a_deleted_account_cannot_sign_in(client, world):
    await _add_second_manager(world)
    assert (
        await client.request("DELETE", "/auth/me", json={"password": PASSWORD})
    ).status_code == 204
    r = await client.post(
        "/auth/login", json={"email": "me@example.org", "password": PASSWORD}
    )
    assert r.status_code == 401
