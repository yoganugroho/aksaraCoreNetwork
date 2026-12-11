"""
File service and the upload route through it (SPEC-files R1-R3, R6; task F2).
Real database (create_all); object storage is faked.
"""

import hashlib
import io
from datetime import UTC, datetime

import fitz
import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.files import types as file_types
from app.files.service import FileService
from app.main import create_app
from app.models import (
    DomainEvent,
    File,
    FileComponent,
    FileStage,
    Journal,
    Manuscript,
    ManuscriptVersion,
    User,
)
from app.services.storage_service import StorageService

PDF_MEDIA = "application/pdf"


def _pdf() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "A manuscript")
    return doc.tobytes()


PDF = _pdf()
EXE = b"MZ\x90\x00" + b"\x00" * 200  # a Windows executable, renamed to .pdf below
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.fixture(autouse=True)
def storage(monkeypatch):
    """Record uploads instead of talking to S3."""
    puts: dict[str, tuple[bytes, str]] = {}

    def fake_init(self):
        self.bucket = "test"

    def fake_upload(self, key, file_obj, content_type):
        puts[key] = (file_obj.read(), content_type)
        return key

    monkeypatch.setattr(StorageService, "__init__", fake_init)
    monkeypatch.setattr(StorageService, "upload", fake_upload)
    return puts


async def _user(db, email="ada@example.org"):
    user = User(email=email, hashed_password="x", full_name="Ada")
    db.add(user)
    await db.commit()
    return user


async def _manuscript(db, owner, journal=None):
    m = Manuscript(
        owner_id=owner.id,
        journal_id=journal.id if journal else None,
        editorial_state="SUBMITTED" if journal else None,
        file_path="manuscripts/x",
        original_filename="old.pdf",
    )
    db.add(m)
    await db.flush()
    v = ManuscriptVersion(manuscript_id=m.id, number=1)
    db.add(v)
    await db.commit()
    return m, v


async def _add(db, m, v, owner, data=PDF, stage=FileStage.SUBMISSION, **kw):
    kw.setdefault(
        "component", FileComponent.MANUSCRIPT if stage == FileStage.SUBMISSION else None
    )
    return await FileService(db).add_file(
        manuscript=m,
        version=v,
        stage=stage,
        data=data,
        original_filename=kw.pop("original_filename", "My Paper (Ada).pdf"),
        uploaded_by=owner.id,
        **kw,
    )


async def _events(db):
    rows = await db.execute(select(DomainEvent).order_by(DomainEvent.seq))
    return rows.scalars().all()


# ── add_file ──────────────────────────────────────────────────────────────


async def test_add_file_stores_the_object_and_the_row(db_session, storage):
    owner = await _user(db_session)
    m, v = await _manuscript(db_session, owner)
    f = await _add(db_session, m, v, owner)
    await db_session.commit()

    row = (await db_session.execute(select(File))).scalar_one()
    assert row.id == f.id
    assert (row.stage, row.component) == (
        FileStage.SUBMISSION,
        FileComponent.MANUSCRIPT,
    )
    assert (row.manuscript_id, row.version_id, row.uploaded_by) == (
        m.id,
        v.id,
        owner.id,
    )
    assert row.original_filename == "My Paper (Ada).pdf"
    assert (row.size_bytes, row.media_type) == (len(PDF), PDF_MEDIA)
    assert row.sha256 == hashlib.sha256(PDF).hexdigest()
    assert row.frozen_at is None and row.anon_status is None
    # Personal mode keeps today's key.
    assert row.storage_key == f"manuscripts/{owner.id}/{m.id}/My Paper (Ada).pdf"
    assert storage[row.storage_key] == (PDF, PDF_MEDIA)


async def test_journal_manuscript_key_has_no_user_id_or_name(db_session, storage):
    owner = await _user(db_session)
    journal = Journal(name="J")
    db_session.add(journal)
    await db_session.commit()
    m, v = await _manuscript(db_session, owner, journal)

    f = await _add(db_session, m, v, owner)
    assert f.storage_key == f"journals/{journal.id}/{f.id}"
    assert list(storage) == [f.storage_key]


async def test_each_upload_emits_files_file_uploaded(db_session):
    owner = await _user(db_session)
    m, v = await _manuscript(db_session, owner)
    f = await _add(db_session, m, v, owner)
    await db_session.commit()

    [ev] = await _events(db_session)
    assert (ev.type, ev.manuscript_id, ev.actor_id) == (
        "files.file.uploaded",
        m.id,
        owner.id,
    )
    assert ev.payload == {
        "file_id": str(f.id),
        "version_id": str(v.id),
        "stage": "SUBMISSION",
    }
    # Ids only: no file name, no hash.
    assert "Ada" not in str(ev.payload)


async def test_rollback_keeps_no_row_and_no_event(db_session):
    owner = await _user(db_session)
    m, v = await _manuscript(db_session, owner)
    await _add(db_session, m, v, owner)
    await db_session.rollback()
    assert (await db_session.execute(select(File))).first() is None
    assert await _events(db_session) == []


async def test_review_copy_cannot_be_uploaded(db_session, storage):
    owner = await _user(db_session)
    m, v = await _manuscript(db_session, owner)
    with pytest.raises(ValueError, match="REVIEW_COPY"):
        await _add(db_session, m, v, owner, stage=FileStage.REVIEW_COPY)
    assert storage == {}


async def test_component_only_for_submission_files(db_session):
    owner = await _user(db_session)
    m, v = await _manuscript(db_session, owner)
    with pytest.raises(ValueError, match="component"):
        await _add(
            db_session,
            m,
            v,
            owner,
            stage=FileStage.SUPPLEMENT,
            component=FileComponent.MANUSCRIPT,
        )


async def test_version_must_belong_to_the_manuscript(db_session):
    owner = await _user(db_session)
    m, _ = await _manuscript(db_session, owner)
    _, other_v = await _manuscript(db_session, owner)
    with pytest.raises(ValueError, match="version"):
        await _add(db_session, m, other_v, owner)


# ── Type and size table (criterion 6) ─────────────────────────────────────


async def test_renamed_exe_is_415(db_session, storage):
    owner = await _user(db_session)
    m, v = await _manuscript(db_session, owner)
    with pytest.raises(HTTPException) as exc:
        await _add(db_session, m, v, owner, data=EXE, original_filename="paper.pdf")
    assert exc.value.status_code == 415
    assert exc.value.detail["type"] == "https://aksara.science/errors/unsupported-file"
    assert exc.value.detail["status"] == 415
    assert storage == {}


async def test_type_allowed_for_one_stage_only(db_session):
    owner = await _user(db_session)
    m, v = await _manuscript(db_session, owner)
    with pytest.raises(HTTPException) as exc:
        await _add(db_session, m, v, owner, data=PNG)
    assert exc.value.status_code == 415
    f = await _add(db_session, m, v, owner, data=PNG, stage=FileStage.SUPPLEMENT)
    assert f.media_type == "image/png"


async def test_oversize_is_413(db_session, storage, monkeypatch):
    owner = await _user(db_session)
    m, v = await _manuscript(db_session, owner)
    rule = file_types.UPLOAD_RULES[FileStage.SUBMISSION]
    monkeypatch.setitem(
        file_types.UPLOAD_RULES,
        FileStage.SUBMISSION,
        file_types.UploadRule(rule.media_types, max_bytes=len(PDF) - 1),
    )
    with pytest.raises(HTTPException) as exc:
        await _add(db_session, m, v, owner)
    assert exc.value.status_code == 413
    assert exc.value.detail["type"] == "https://aksara.science/errors/file-too-large"
    assert storage == {}


def test_the_table_matches_the_spec():
    rules = file_types.UPLOAD_RULES
    mb = 1024 * 1024
    assert FileStage.REVIEW_COPY not in rules
    assert rules[FileStage.SUBMISSION].max_bytes == 50 * mb
    assert rules[FileStage.SUPPLEMENT].max_bytes == 50 * mb
    assert rules[FileStage.REVIEW_ATTACHMENT].max_bytes == 20 * mb
    assert rules[FileStage.DECISION_ATTACHMENT].max_bytes == 20 * mb
    pdf, docx = file_types.PDF, file_types.DOCX
    assert rules[FileStage.SUBMISSION].media_types == {pdf, docx}
    assert rules[FileStage.SUPPLEMENT].media_types == {
        pdf,
        docx,
        file_types.XLSX,
        file_types.CSV,
        file_types.PNG,
        file_types.JPEG,
        file_types.ZIP,
    }
    assert rules[FileStage.REVIEW_ATTACHMENT].media_types == {pdf}
    # files M2 delta 1
    assert rules[FileStage.COPYEDIT].max_bytes == 50 * mb
    assert rules[FileStage.COPYEDIT].media_types == {pdf, docx}
    assert rules[FileStage.GALLEY].max_bytes == 50 * mb
    assert rules[FileStage.GALLEY].media_types == {pdf}


# ── Draft and frozen versions ─────────────────────────────────────────────


async def test_remove_and_list_in_a_draft(db_session):
    owner = await _user(db_session)
    m, v = await _manuscript(db_session, owner)
    service = FileService(db_session)
    main = await _add(db_session, m, v, owner)
    supp = await _add(db_session, m, v, owner, data=PNG, stage=FileStage.SUPPLEMENT)
    await db_session.commit()

    assert {f.id for f in await service.list_files(m.id)} == {main.id, supp.id}
    assert [
        f.id for f in await service.list_files(m.id, stage=FileStage.SUPPLEMENT)
    ] == [supp.id]
    assert [f.id for f in await service.list_files(m.id, version_id=v.id)] != []

    await service.remove_file(supp)
    await db_session.commit()
    assert [f.id for f in await service.list_files(m.id)] == [main.id]


async def test_frozen_version_refuses_add_and_remove(db_session):
    owner = await _user(db_session)
    m, v = await _manuscript(db_session, owner)
    service = FileService(db_session)
    f = await _add(db_session, m, v, owner)
    await service.freeze_version(v)
    await db_session.commit()

    assert v.submitted_at is not None
    assert f.frozen_at is not None
    for attempt in (
        lambda: _add(db_session, m, v, owner),
        lambda: service.remove_file(f),
    ):
        with pytest.raises(HTTPException) as exc:
            await attempt()
        assert exc.value.status_code == 409
        assert exc.value.detail["type"] == "https://aksara.science/errors/conflict"
    assert len(await service.list_files(m.id)) == 1


@pytest.mark.parametrize("stage", [FileStage.SUBMISSION, FileStage.SUPPLEMENT])
async def test_frozen_version_refuses_the_authors_files(db_session, stage):
    owner = await _user(db_session)
    m, v = await _manuscript(db_session, owner)
    await FileService(db_session).freeze_version(v)
    await db_session.commit()

    with pytest.raises(HTTPException) as exc:
        await _add(db_session, m, v, owner, stage=stage)
    assert exc.value.status_code == 409


@pytest.mark.parametrize(
    "stage",
    [
        FileStage.REVIEW_ATTACHMENT,
        FileStage.DECISION_ATTACHMENT,
        # Production files belong to the accepted version (production R1).
        FileStage.COPYEDIT,
        FileStage.GALLEY,
    ],
)
async def test_attachments_are_added_to_a_submitted_version(
    db_session, monkeypatch, stage
):
    """Reviewers and editors attach files to the version they review or
    decide on, which is submitted by then. Once added they stay."""
    from app.workers import file_tasks

    monkeypatch.setattr(
        file_tasks.process_review_copy, "apply_async", lambda *a, **k: None
    )
    owner = await _user(db_session)
    m, v = await _manuscript(db_session, owner)
    service = FileService(db_session)
    await service.freeze_version(v)
    await db_session.commit()

    attachment = await _add(db_session, m, v, owner, stage=stage)
    await db_session.commit()

    assert attachment.version_id == v.id
    with pytest.raises(HTTPException) as exc:
        await service.remove_file(attachment)
    assert exc.value.status_code == 409


async def test_freeze_is_idempotent(db_session):
    owner = await _user(db_session)
    m, v = await _manuscript(db_session, owner)
    service = FileService(db_session)
    await _add(db_session, m, v, owner)
    first = datetime(2026, 1, 1, tzinfo=UTC)
    v.submitted_at = first
    await service.freeze_version(v)
    assert v.submitted_at == first


# ── The upload route goes through the service (criterion 7, second half) ──


@pytest.fixture
async def client(db_session):
    owner = await _user(db_session, "owner@example.org")
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: owner
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        ac.owner = owner
        yield ac


def _upload(client, data, name="paper.pdf"):
    return client.post(
        "/manuscripts/upload",
        files={"file": (name, io.BytesIO(data), "application/pdf")},
    )


async def test_upload_route_fills_old_columns_and_the_file_row(
    client, db_session, storage
):
    resp = await _upload(client, PDF)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["original_filename"] == "paper.pdf"
    assert body["status"] == "UPLOADED"

    m = (await db_session.execute(select(Manuscript))).scalar_one()
    v = (await db_session.execute(select(ManuscriptVersion))).scalar_one()
    f = (await db_session.execute(select(File))).scalar_one()
    assert str(m.id) == body["id"]
    assert (m.file_path, m.original_filename, m.file_size_bytes) == (
        f.storage_key,
        "paper.pdf",
        len(PDF),
    )
    assert m.file_path == f"manuscripts/{client.owner.id}/{m.id}/paper.pdf"
    assert m.journal_id is None
    assert (v.manuscript_id, v.number, v.submitted_at) == (m.id, 1, None)
    assert (f.version_id, f.stage, f.component) == (
        v.id,
        FileStage.SUBMISSION,
        FileComponent.MANUSCRIPT,
    )
    assert storage[f.storage_key] == (PDF, PDF_MEDIA)
    assert [e.type for e in await _events(db_session)] == ["files.file.uploaded"]


async def test_upload_route_refuses_an_exe_and_a_docx(
    client, db_session, storage, monkeypatch
):
    resp = await _upload(client, EXE)
    assert resp.status_code == 415
    assert (
        resp.json()["detail"]["type"]
        == "https://aksara.science/errors/unsupported-file"
    )

    # SUBMISSION accepts DOCX, but the personal AI review reads PDFs only.
    monkeypatch.setattr(file_types, "detect_media_type", lambda data: file_types.DOCX)
    resp = await _upload(client, b"PK\x03\x04docx", "paper.docx")
    assert resp.status_code == 415
    assert "PDF" in resp.json()["detail"]["detail"]

    assert storage == {}
    assert (await db_session.execute(select(Manuscript))).first() is None


async def test_upload_route_oversize_is_413(client, db_session, storage, monkeypatch):
    rule = file_types.UPLOAD_RULES[FileStage.SUBMISSION]
    monkeypatch.setitem(
        file_types.UPLOAD_RULES,
        FileStage.SUBMISSION,
        file_types.UploadRule(rule.media_types, max_bytes=10),
    )
    resp = await _upload(client, PDF)
    assert resp.status_code == 413
    assert storage == {}
    assert (await db_session.execute(select(Manuscript))).first() is None
