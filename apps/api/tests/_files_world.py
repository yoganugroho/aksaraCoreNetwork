"""
Shared setup for the files access and download tests: a journal with staff,
a journal manuscript with one file per stage, and an API client whose
current user can be switched. Reading objects from storage is faked.
"""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models import (
    AnonStatus,
    EditorAssignment,
    File,
    FileComponent,
    FileStage,
    Journal,
    JournalMembership,
    Manuscript,
    ManuscriptVersion,
    RoleEnum,
    User,
)
from app.services.storage_service import StorageService

R = RoleEnum


class World:
    def __init__(self, db):
        self.db = db
        self.current: User | None = None

    async def setup(self):
        self.journal = Journal(name="Here")
        self.other = Journal(name="Elsewhere")
        self.db.add_all([self.journal, self.other])
        await self.db.commit()
        self.author = await self.user("author@example.org")
        self.manuscript, self.version = await self.manuscript_for(
            self.author, self.journal
        )
        self.files = {
            stage: await self.file(self.manuscript, self.version, stage)
            for stage in FileStage
        }

    async def user(self, email, *roles, journal=None, platform=False):
        user = User(
            email=email, hashed_password="x", full_name=email.split("@")[0].title()
        )
        self.db.add(user)
        await self.db.flush()
        if platform:
            self.db.add(
                JournalMembership(user_id=user.id, journal_id=None, role=R.SUPER_ADMIN)
            )
        for role in roles:
            self.db.add(
                JournalMembership(
                    user_id=user.id, journal_id=(journal or self.journal).id, role=role
                )
            )
        if R.ASSOCIATE_EDITOR in roles and journal is None:
            # Associate editors see only assigned manuscripts (editorial-workflow
            # R2); here they stand in for the manuscript's handling editor.
            self.db.add(
                EditorAssignment(manuscript_id=self.manuscript.id, user_id=user.id)
            )
        await self.db.commit()
        return user

    async def manuscript_for(self, owner, journal=None):
        m = Manuscript(
            owner_id=owner.id,
            journal_id=journal.id if journal else None,
            editorial_state="SUBMITTED" if journal else None,
            file_path="manuscripts/legacy.pdf",
            original_filename="Ada Author - final.pdf",
        )
        self.db.add(m)
        await self.db.flush()
        v = ManuscriptVersion(manuscript_id=m.id, number=1)
        self.db.add(v)
        await self.db.commit()
        return m, v

    async def file(self, manuscript, version, stage, media_type="application/pdf"):
        f = File(
            id=uuid.uuid4(),
            manuscript_id=manuscript.id,
            version_id=version.id,
            stage=stage,
            component=FileComponent.MANUSCRIPT
            if stage == FileStage.SUBMISSION
            else None,
            storage_key=f"journals/{manuscript.journal_id}/{uuid.uuid4()}",
            original_filename="Ada Author - final.pdf",
            size_bytes=1234,
            sha256="ab" * 32,
            media_type=media_type,
            uploaded_by=manuscript.owner_id,
            anon_status=AnonStatus.NOT_REQUIRED
            if stage == FileStage.REVIEW_COPY
            else None,
        )
        self.db.add(f)
        await self.db.commit()
        return f


@pytest.fixture
async def world(db_session):
    w = World(db_session)
    await w.setup()
    return w


@pytest.fixture
def fake_storage(monkeypatch):
    """Record object reads and serve fixed bytes instead of talking to S3."""
    reads = []

    def fake_init(self):
        self.bucket = "test"

    def fake_open(self, key):
        reads.append(key)
        return iter([b"%PDF-1.4 ", b"file bytes"]), 19

    monkeypatch.setattr(StorageService, "__init__", fake_init)
    monkeypatch.setattr(StorageService, "open_object", fake_open)
    return reads


@pytest.fixture
async def client(world, db_session, fake_storage):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: world.current
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac
