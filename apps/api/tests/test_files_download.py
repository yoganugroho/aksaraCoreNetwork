"""
Downloads and file listings (SPEC-files R3, R5; criteria 4 and 5, task F3).

Downloads stream through the API: /files/{id}/download returns a 5-minute
signed link to /files/download/{token}, which streams the file under the
generated name.
"""

import io
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.security import (
    JWTError,
    create_access_token,
    create_file_download_token,
    decode_access_token,
)
from app.files import access
from app.main import create_app
from app.models import DomainEvent, FileStage, JournalMembership
from app.routers import files as files_router
from app.schemas.file import AuthorFileView, ReviewerFileView, StaffFileView
from app.services.storage_service import StorageService

from . import _files_world

# Shared fixtures and helpers
R = _files_world.R
world = _files_world.world
client = _files_world.client
fake_storage = _files_world.fake_storage


async def _events(db, type):
    rows = await db.execute(select(DomainEvent).where(DomainEvent.type == type))
    return rows.scalars().all()


async def _link(client, f):
    resp = await client.get(f"/files/{f.id}/download")
    assert resp.status_code == 200, resp.text
    return resp.json()


# ── GET /files/{id}/download, then the link ───────────────────────────────


async def test_link_is_valid_5_minutes_and_streams_under_the_generated_name(
    world, client, fake_storage
):
    world.current = await world.user("ae@example.org", R.ASSOCIATE_EDITOR)
    f = world.files[FileStage.REVIEW_COPY]
    before = datetime.now(UTC)

    body = await _link(client, f)
    assert body["filename"] == f"{f.id.hex[:8]}-v1-review-copy.pdf"
    assert body["url"].startswith("/files/download/")
    expires_at = datetime.fromisoformat(body["expires_at"])
    assert (
        before + timedelta(seconds=299)
        <= expires_at
        <= datetime.now(UTC) + timedelta(seconds=301)
    )
    # Nothing in the link names the authors or points into storage.
    assert "Ada" not in body["url"] and f.storage_key not in body["url"]

    world.current = None  # a plain link: no session needed
    resp = await client.get(body["url"])
    assert resp.status_code == 200
    assert resp.content == b"%PDF-1.4 file bytes"
    assert (
        resp.headers["content-disposition"]
        == f'attachment; filename="{body["filename"]}"'
    )
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["content-length"] == "19"
    assert resp.headers["cache-control"] == "private, no-store"
    assert fake_storage == [f.storage_key]


async def test_the_database_connection_is_free_while_the_file_streams(
    world, client, db_session, monkeypatch, fake_storage
):
    """Otherwise each slow download holds one, and the pool has 30."""
    world.current = world.author
    body = await _link(client, world.files[FileStage.SUBMISSION])
    held = []

    def open_object(self, key):
        held.append(db_session.in_transaction())
        return iter([b"%PDF"]), 4

    monkeypatch.setattr(StorageService, "open_object", open_object)
    assert (await client.get(body["url"])).content == b"%PDF"
    assert held == [False]


async def test_expired_link_fails(world, client, monkeypatch, fake_storage):
    world.current = world.author
    monkeypatch.setattr(files_router, "DOWNLOAD_TTL", timedelta(seconds=-1))
    body = await _link(client, world.files[FileStage.SUBMISSION])
    assert (await client.get(body["url"])).status_code == 404
    assert fake_storage == []


async def test_altered_or_foreign_tokens_fail(world, client, fake_storage):
    world.current = world.author
    f = world.files[FileStage.SUBMISSION]
    url = (await _link(client, f))["url"]
    token = url.rsplit("/", 1)[1]

    altered = token[:-2] + ("aa" if not token.endswith("aa") else "bb")
    for bad in (altered, create_access_token(str(world.author.id)), "not-a-token"):
        assert (await client.get(f"/files/download/{bad}")).status_code == 404
    assert fake_storage == []


def test_a_download_token_cannot_sign_in():
    token = create_file_download_token(uuid.uuid4(), uuid.uuid4(), timedelta(minutes=5))
    with pytest.raises(JWTError):
        decode_access_token(token)


async def test_access_is_checked_again_when_the_link_is_used(world, client, db_session):
    ae = await world.user("ae@example.org", R.ASSOCIATE_EDITOR)
    world.current = ae
    url = (await _link(client, world.files[FileStage.SUBMISSION]))["url"]

    await db_session.execute(
        delete(JournalMembership).where(JournalMembership.user_id == ae.id)
    )
    await db_session.commit()
    assert (await client.get(url)).status_code == 404


async def test_a_link_is_for_its_own_user_and_file(world, client):
    """A token names one file and one user; a stranger's token for the file fails."""
    stranger = await world.user("nobody@example.org")
    f = world.files[FileStage.SUBMISSION]
    token = create_file_download_token(f.id, stranger.id, timedelta(minutes=5))
    assert (await client.get(f"/files/download/{token}")).status_code == 404


@pytest.mark.parametrize(
    ("stage", "media_type", "name"),
    [
        (FileStage.SUBMISSION, "application/pdf", "v1-submission.pdf"),
        (FileStage.SUPPLEMENT, "image/png", "v1-supplement.png"),
        (
            FileStage.SUPPLEMENT,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "v1-supplement.docx",
        ),
        (
            FileStage.DECISION_ATTACHMENT,
            "application/pdf",
            "v1-decision-attachment.pdf",
        ),
        (FileStage.SUPPLEMENT, "application/x-unknown", "v1-supplement.bin"),
    ],
)
async def test_generated_name_per_stage_and_type(
    world, client, stage, media_type, name
):
    f = await world.file(world.manuscript, world.version, stage, media_type)
    world.current = await world.user("m@example.org", R.JOURNAL_MANAGER)
    body = await _link(client, f)
    assert body["filename"] == f"{f.id.hex[:8]}-{name}"
    resp = await client.get(body["url"])
    assert resp.headers["content-type"].split(";")[0] == media_type


async def test_each_download_emits_files_file_downloaded(world, client, db_session):
    ae = await world.user("ae@example.org", R.ASSOCIATE_EDITOR)
    f = world.files[FileStage.SUBMISSION]
    for user in (ae, world.author):
        world.current = user
        await _link(client, f)

    events = await _events(db_session, "files.file.downloaded")
    assert [(e.actor_id, e.manuscript_id, e.journal_id) for e in events] == [
        (ae.id, world.manuscript.id, world.journal.id),
        (world.author.id, world.manuscript.id, world.journal.id),
    ]
    assert [e.payload for e in events] == [
        {"file_id": str(f.id), "viewer_role": "STAFF"},
        {"file_id": str(f.id), "viewer_role": "AUTHOR"},
    ]


async def test_refused_download_emits_nothing(world, client, db_session):
    world.current = await world.user("nobody@example.org")
    f = world.files[FileStage.SUBMISSION]
    assert (await client.get(f"/files/{f.id}/download")).status_code == 404
    assert await _events(db_session, "files.file.downloaded") == []


def test_download_lifetime_is_5_minutes():
    assert timedelta(minutes=5) == access.DOWNLOAD_TTL


# ── Against the real dev storage ──────────────────────────────────────────


@pytest.fixture
def real_storage():
    """The dev SeaweedFS from `make infra`; skipped when it isn't reachable."""
    try:
        storage = StorageService()
        storage.client.head_bucket(Bucket=storage.bucket)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"object storage not reachable: {type(exc).__name__}")
    key = f"test-f3/{uuid.uuid4()}"
    storage.upload(key, io.BytesIO(b"%PDF-1.4 real storage"), "application/pdf")
    yield key
    storage.delete_file(key)


async def test_streams_from_real_storage(world, db_session, real_storage):
    f = world.files[FileStage.SUBMISSION]
    f.storage_key = real_storage
    await db_session.commit()

    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: world.author
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        body = (await ac.get(f"/files/{f.id}/download")).json()
        resp = await ac.get(body["url"])
    assert resp.status_code == 200
    assert resp.content == b"%PDF-1.4 real storage"
    assert (
        resp.headers["content-disposition"]
        == f'attachment; filename="{body["filename"]}"'
    )


# ── GET /manuscripts/{id}/files ───────────────────────────────────────────


async def test_staff_list_shows_every_file_with_the_staff_schema(world, client):
    world.current = await world.user("m@example.org", R.JOURNAL_MANAGER)
    items = (await client.get(f"/manuscripts/{world.manuscript.id}/files")).json()
    assert {i["id"] for i in items} == {str(f.id) for f in world.files.values()}
    assert set(items[0]) == set(StaffFileView.model_fields)
    assert items[0]["original_filename"] == "Ada Author - final.pdf"


async def test_author_list_shows_only_files_the_author_may_download(world, client):
    world.current = world.author
    items = (await client.get(f"/manuscripts/{world.manuscript.id}/files")).json()
    expected = {
        FileStage.SUBMISSION,
        FileStage.SUPPLEMENT,
        FileStage.REVIEW_COPY,
        # production files (files M2 delta 4)
        FileStage.COPYEDIT,
        FileStage.GALLEY,
    }
    assert {i["id"] for i in items} == {str(world.files[s].id) for s in expected}
    assert set(items[0]) == set(AuthorFileView.model_fields)
    assert "uploaded_by" not in items[0] and "sha256" not in items[0]


async def test_list_is_404_for_anyone_else(world, client):
    for user in (
        await world.user("nobody@example.org"),
        await world.user("rev@example.org", R.REVIEWER),
        await world.user("away@example.org", R.JOURNAL_MANAGER, journal=world.other),
    ):
        world.current = user
        assert (
            await client.get(f"/manuscripts/{world.manuscript.id}/files")
        ).status_code == 404
    world.current = world.author
    assert (await client.get(f"/manuscripts/{uuid.uuid4()}/files")).status_code == 404


def test_reviewer_schema_is_id_generated_name_size_and_type_only():
    assert set(ReviewerFileView.model_fields) == {
        "id",
        "filename",
        "size_bytes",
        "media_type",
    }


async def test_an_articles_own_galley_is_not_served_here(world, client):
    """A hand-entered article's galley has no manuscript (files M2 delta 2);
    `publishing` serves it, so the file routes give 404 instead of failing."""
    from app.models.file import File
    from app.models.publishing import Article, Issue

    issue = Issue(journal_id=world.journal.id, volume=1, number="1", year=2026)
    world.db.add(issue)
    await world.db.flush()
    article = Article(journal_id=world.journal.id, issue_id=issue.id, source="MANUAL")
    world.db.add(article)
    await world.db.flush()
    galley = File(
        article_id=article.id,
        stage=FileStage.GALLEY,
        storage_key=f"journals/{world.journal.id}/{uuid.uuid4()}",
        original_filename="back-issue.pdf",
        media_type="application/pdf",
    )
    world.db.add(galley)
    await world.db.commit()
    world.current = await world.user("eic@example.org", R.EDITOR_IN_CHIEF)
    assert (await client.get(f"/files/{galley.id}/download")).status_code == 404
