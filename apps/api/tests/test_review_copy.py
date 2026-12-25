"""
Review copies (SPEC-files R4; criteria 2 and 3; task F6): creating one,
the strip-check-scan task on the `files` queue, editor confirmation and
is_releasable. Reviewer attachments and what authors get of them (task F7).

Storage is faked with a dict; the PDFs are built here with PyMuPDF.
"""

import uuid

import fitz
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.files import access
from app.files.identity_scan import EMAIL, NAME, Identity
from app.files.pdf_anonymize import check_pdf
from app.files.review_copy import (
    BlindMode,
    author_copy_of,
    create_review_copy,
    is_releasable,
)
from app.files.service import FileService
from app.files.types import DOCX
from app.models import AnonStatus, DomainEvent, File, FileStage, JournalMembership
from app.services.storage_service import StorageService
from app.workers import file_tasks

from . import _files_world

from .queued_tasks import send_at_once

R = _files_world.R
world = _files_world.world
client = _files_world.client
fake_storage = _files_world.fake_storage

CANARY = "Qzxwcanaryauthor"
IDENTITIES = [
    Identity(NAME, "Ada Author"),
    Identity(EMAIL, "ada@example.org"),
    Identity(NAME, CANARY),
]


def _pdf(*pages: str, metadata_author: str | None = None) -> bytes:
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
    if metadata_author:
        doc.set_metadata({"author": metadata_author, "creator": metadata_author})
    return doc.tobytes()


def _image_only_pdf() -> bytes:
    doc = fitz.open()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20), False)
    pix.clear_with(200)
    doc.new_page().insert_image(fitz.Rect(72, 72, 300, 300), pixmap=pix)
    return doc.tobytes()


@pytest.fixture
def objects(monkeypatch):
    """A dict standing in for object storage: key -> bytes."""
    store: dict[str, bytes] = {}

    def fake_init(self):
        self.bucket = "test"

    def fake_upload(self, key, file_obj, content_type):
        store[key] = file_obj.read()
        return key

    monkeypatch.setattr(StorageService, "__init__", fake_init)
    monkeypatch.setattr(StorageService, "upload", fake_upload)
    monkeypatch.setattr(StorageService, "download_to_bytes", lambda self, k: store[k])
    return store


@pytest.fixture
def queued(monkeypatch):
    """Record apply_async calls on the review-copy task instead of using Redis."""
    calls = []

    def fake_apply_async(args=None, kwargs=None, **options):
        calls.append({"args": args, **options})

    send_at_once(monkeypatch)
    monkeypatch.setattr(file_tasks.process_review_copy, "apply_async", fake_apply_async)
    return calls


async def _source(world, objects, data: bytes) -> File:
    source = world.files[FileStage.SUBMISSION]
    objects[source.storage_key] = data
    return source


async def _double_blind_copy(world, objects, queued, data: bytes) -> File:
    """A double-blind copy, processed by the task as the worker would."""
    source = await _source(world, objects, data)
    copy = await create_review_copy(
        world.db, source, BlindMode.DOUBLE_BLIND, IDENTITIES
    )
    copy_id = copy.id  # read before expire_all()
    await world.db.commit()
    file_tasks.process_review_copy.run(*queued[-1]["args"])
    world.db.expire_all()
    return await world.db.get(File, copy_id)


async def _events(db, type_):
    rows = await db.execute(select(DomainEvent).where(DomainEvent.type == type_))
    return rows.scalars().all()


# ── create_review_copy ─────────────────────────────────────────────────────


async def test_single_blind_copy_points_at_the_source(world, objects, queued):
    source = await _source(world, objects, _pdf("Ada Author wrote this"))

    copy = await create_review_copy(
        world.db, source, BlindMode.SINGLE_BLIND, IDENTITIES
    )
    await world.db.commit()

    assert copy.stage == FileStage.REVIEW_COPY
    assert copy.anon_status == AnonStatus.NOT_REQUIRED
    assert copy.derived_from_id == source.id
    assert copy.version_id == source.version_id
    assert copy.storage_key == source.storage_key
    assert copy.sha256 == source.sha256
    assert queued == []
    assert is_releasable(copy)


async def test_double_blind_copy_starts_pending_and_is_queued_after_commit(
    world, objects, queued
):
    source = await _source(world, objects, _pdf("Methods"))

    copy = await create_review_copy(
        world.db, source, BlindMode.DOUBLE_BLIND, IDENTITIES
    )
    assert queued == []  # nothing before commit
    await world.db.commit()

    assert copy.anon_status == AnonStatus.PENDING
    assert copy.storage_key == f"journals/{world.journal.id}/{copy.id}"
    assert copy.storage_key != source.storage_key
    assert not is_releasable(copy)
    assert len(queued) == 1
    assert queued[0]["args"][0] == str(copy.id)
    # The identity strings travel with the task but never reach logs.
    assert "Ada" not in queued[0]["argsrepr"]
    assert str(copy.id) in queued[0]["argsrepr"]


async def test_a_rolled_back_copy_queues_nothing(world, objects, queued):
    source = await _source(world, objects, _pdf("Methods"))

    await create_review_copy(world.db, source, BlindMode.DOUBLE_BLIND, IDENTITIES)
    await world.db.rollback()

    assert queued == []


async def test_a_non_pdf_source_is_refused(world, objects, queued):
    source = world.files[FileStage.SUPPLEMENT]
    source.media_type = DOCX
    await world.db.commit()

    with pytest.raises(HTTPException) as refused:
        await create_review_copy(world.db, source, BlindMode.DOUBLE_BLIND, IDENTITIES)

    assert refused.value.status_code == 415


async def test_a_review_copy_is_not_a_source(world, objects, queued):
    with pytest.raises(ValueError):
        await create_review_copy(
            world.db,
            world.files[FileStage.REVIEW_COPY],
            BlindMode.DOUBLE_BLIND,
            IDENTITIES,
        )


async def test_a_personal_manuscript_gets_no_review_copy(world, objects, queued):
    manuscript, version = await world.manuscript_for(world.author)
    source = await world.file(manuscript, version, FileStage.SUBMISSION)

    with pytest.raises(ValueError):
        await create_review_copy(world.db, source, BlindMode.SINGLE_BLIND, IDENTITIES)


# ── The task: strip, check, scan ───────────────────────────────────────────


async def test_clean_text_with_metadata_gives_a_clean_stripped_copy(
    world, objects, queued
):
    copy = await _double_blind_copy(
        world, objects, queued, _pdf("Methods and results", metadata_author=CANARY)
    )

    assert copy.anon_status == AnonStatus.CLEAN
    stored = objects[copy.storage_key]
    assert check_pdf(stored) == []
    assert CANARY.encode() not in fitz.open(stream=stored).tobytes(expand=255)
    assert copy.size_bytes == len(stored)
    assert copy.media_type == "application/pdf"
    assert copy.anon_report == {"hits": [], "pages_without_text": []}
    assert not is_releasable(copy)  # an editor must confirm first


async def test_names_in_the_text_give_hits_with_a_report(world, objects, queued):
    copy = await _double_blind_copy(
        world, objects, queued, _pdf("By Ada Author, ada@example.org", "Methods")
    )

    assert copy.anon_status == AnonStatus.HITS
    kinds = {(hit["page"], hit["kind"]) for hit in copy.anon_report["hits"]}
    assert kinds == {(1, NAME), (1, EMAIL)}
    assert all("excerpt" in hit for hit in copy.anon_report["hits"])


async def test_an_image_only_pdf_is_not_scanned(world, objects, queued):
    copy = await _double_blind_copy(world, objects, queued, _image_only_pdf())

    assert copy.anon_status == AnonStatus.NOT_SCANNED
    assert copy.anon_report["pages_without_text"] == [1]


async def test_a_corrupt_pdf_fails_and_stores_nothing(world, objects, queued):
    copy = await _double_blind_copy(world, objects, queued, b"%PDF-1.7 broken")

    assert copy.anon_status == AnonStatus.FAILED
    assert copy.storage_key not in objects
    assert copy.anon_report["error"]
    failed = await _events(world.db, "files.review_copy.failed")
    assert len(failed) == 1
    assert failed[0].payload["file_id"] == str(copy.id)
    assert failed[0].actor_type.value == "SYSTEM"
    assert not is_releasable(copy)


async def test_the_task_leaves_a_processed_copy_alone(world, objects, queued):
    copy = await _double_blind_copy(world, objects, queued, _pdf("Methods"))
    objects.pop(copy.storage_key)

    file_tasks.process_review_copy.run(*queued[-1]["args"])  # delivered twice

    assert copy.storage_key not in objects


def test_the_task_is_routed_to_the_files_queue():
    from app.workers.celery_app import celery_app

    route = celery_app.amqp.router.route({}, file_tasks.process_review_copy.name)
    assert route["queue"].name == "files"
    assert "app.workers.file_tasks" in celery_app.conf.include


# ── is_releasable ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("status", "confirmed", "releasable"),
    [
        (AnonStatus.NOT_REQUIRED, False, True),
        (AnonStatus.PENDING, False, False),
        (AnonStatus.FAILED, False, False),
        (AnonStatus.CLEAN, False, False),
        (AnonStatus.HITS, False, False),
        (AnonStatus.NOT_SCANNED, False, False),
        (AnonStatus.CLEAN, True, True),
        (AnonStatus.HITS, True, True),
        (AnonStatus.NOT_SCANNED, True, True),
    ],
)
def test_is_releasable(status, confirmed, releasable):
    from datetime import UTC, datetime

    copy = File(
        stage=FileStage.REVIEW_COPY,
        anon_status=status,
        confirmed_at=datetime.now(UTC) if confirmed else None,
    )
    assert is_releasable(copy) is releasable


def test_only_review_copies_are_releasable():
    assert not is_releasable(File(stage=FileStage.SUBMISSION))


# ── Confirmation ───────────────────────────────────────────────────────────


async def _copy_with(world, status: AnonStatus) -> File:
    copy = world.files[FileStage.REVIEW_COPY]
    copy.anon_status = status
    copy.anon_report = {"hits": [], "pages_without_text": []}
    await world.db.commit()
    return copy


async def test_staff_confirm_a_clean_copy(world, client):
    copy = await _copy_with(world, AnonStatus.CLEAN)
    editor = await world.user("editor@example.org", R.ASSOCIATE_EDITOR)
    world.current = editor

    response = await client.post(f"/files/{copy.id}/confirm-review-copy", json={})

    assert response.status_code == 200
    body = response.json()
    assert body["confirmed_by"] == str(editor.id)
    assert body["confirmed_at"]
    copy_id = copy.id  # read before expire_all()
    world.db.expire_all()
    assert is_releasable(await world.db.get(File, copy_id))
    confirmed = await _events(world.db, "files.review_copy.confirmed")
    assert [e.payload["file_id"] for e in confirmed] == [str(copy_id)]


@pytest.mark.parametrize("status", [AnonStatus.HITS, AnonStatus.NOT_SCANNED])
async def test_warnings_must_be_acknowledged(world, client, status):
    copy = await _copy_with(world, status)
    world.current = await world.user("editor@example.org", R.ASSOCIATE_EDITOR)

    refused = await client.post(f"/files/{copy.id}/confirm-review-copy", json={})
    accepted = await client.post(
        f"/files/{copy.id}/confirm-review-copy", json={"acknowledge_warnings": True}
    )

    assert refused.status_code == 422
    assert accepted.status_code == 200


@pytest.mark.parametrize(
    "status", [AnonStatus.FAILED, AnonStatus.PENDING, AnonStatus.NOT_REQUIRED]
)
async def test_copies_that_cannot_be_confirmed(world, client, status):
    copy = await _copy_with(world, status)
    world.current = await world.user("editor@example.org", R.ASSOCIATE_EDITOR)

    response = await client.post(
        f"/files/{copy.id}/confirm-review-copy", json={"acknowledge_warnings": True}
    )

    assert response.status_code == 409
    assert await _events(world.db, "files.review_copy.confirmed") == []


async def test_confirming_twice_changes_nothing(world, client):
    copy = await _copy_with(world, AnonStatus.CLEAN)
    first = await world.user("first@example.org", R.ASSOCIATE_EDITOR)
    second = await world.user("second@example.org", R.EDITOR_IN_CHIEF)

    world.current = first
    await client.post(f"/files/{copy.id}/confirm-review-copy", json={})
    world.current = second
    again = await client.post(f"/files/{copy.id}/confirm-review-copy", json={})

    assert again.status_code == 200
    assert again.json()["confirmed_by"] == str(first.id)
    assert len(await _events(world.db, "files.review_copy.confirmed")) == 1


async def test_the_author_cannot_confirm_even_as_staff(world, client):
    copy = await _copy_with(world, AnonStatus.CLEAN)
    world.db.add(
        JournalMembership(
            user_id=world.author.id, journal_id=world.journal.id, role=R.EDITOR_IN_CHIEF
        )
    )
    await world.db.commit()
    world.current = world.author

    response = await client.post(f"/files/{copy.id}/confirm-review-copy", json={})

    assert response.status_code == 404
    copy_id = copy.id  # read before expire_all()
    world.db.expire_all()
    assert (await world.db.get(File, copy_id)).confirmed_at is None


async def test_outsiders_cannot_confirm(world, client):
    copy = await _copy_with(world, AnonStatus.CLEAN)
    outsiders = [
        await world.user(
            "elsewhere@example.org", R.JOURNAL_MANAGER, journal=world.other
        ),
        await world.user("nobody@example.org"),
    ]

    for user in outsiders:
        world.current = user
        response = await client.post(f"/files/{copy.id}/confirm-review-copy", json={})
        assert response.status_code == 404


async def test_a_file_that_is_not_a_review_copy_is_not_found(world, client):
    world.current = await world.user("editor@example.org", R.ASSOCIATE_EDITOR)
    source = world.files[FileStage.SUBMISSION]

    response = await client.post(f"/files/{source.id}/confirm-review-copy", json={})

    assert response.status_code == 404


async def test_an_unknown_file_is_not_found(world, client):
    world.current = await world.user("editor@example.org", R.ASSOCIATE_EDITOR)

    response = await client.post(f"/files/{uuid.uuid4()}/confirm-review-copy", json={})

    assert response.status_code == 404


# ── Downloads of unfinished copies ─────────────────────────────────────────


@pytest.mark.parametrize("status", [AnonStatus.FAILED, AnonStatus.PENDING])
async def test_failed_and_pending_copies_cannot_be_downloaded(world, client, status):
    copy = await _copy_with(world, status)
    editor = await world.user("editor@example.org", R.ASSOCIATE_EDITOR)

    for user in (editor, world.author):
        world.current = user
        response = await client.get(f"/files/{copy.id}/download")
        assert response.status_code == 404


async def test_staff_can_download_an_unconfirmed_copy_to_check_it(world, client):
    copy = await _copy_with(world, AnonStatus.HITS)
    world.current = await world.user("editor@example.org", R.ASSOCIATE_EDITOR)

    response = await client.get(f"/files/{copy.id}/download")

    assert response.status_code == 200


# ── Reviewer attachments (F7) ──────────────────────────────────────────────

REVIEWER_CANARY = "Qzxwcanaryreviewer"


def _annotated_pdf() -> bytes:
    """A reviewer's annotated PDF: their name in the metadata and on a note."""
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Comments on the methods section")
    note = page.add_text_annot((100, 100), "Check this table")
    note.set_info(title=REVIEWER_CANARY)
    note.update()
    doc.set_metadata({"author": REVIEWER_CANARY})
    return doc.tobytes()


async def _upload_attachment(world, queued, data: bytes) -> File:
    reviewer = await world.user("reviewer@example.org")
    attachment = await FileService(world.db).add_file(
        manuscript=world.manuscript,
        version=world.version,
        stage=FileStage.REVIEW_ATTACHMENT,
        data=data,
        original_filename=f"{REVIEWER_CANARY} comments.pdf",
        uploaded_by=reviewer.id,
    )
    await world.db.commit()
    return attachment


async def _derived(world, attachment) -> File | None:
    rows = await world.db.execute(
        select(File).where(File.derived_from_id == attachment.id)
    )
    return rows.scalar_one_or_none()


async def test_an_attachment_upload_gets_a_stripped_copy(world, objects, queued):
    attachment = await _upload_attachment(world, queued, _annotated_pdf())
    attachment_id = attachment.id

    copy = await _derived(world, attachment)
    assert copy.stage == FileStage.REVIEW_ATTACHMENT
    assert copy.anon_status == AnonStatus.PENDING
    assert copy.storage_key != attachment.storage_key
    # Nothing the author could see names the reviewer.
    assert copy.uploaded_by is None
    assert REVIEWER_CANARY not in copy.original_filename
    assert await author_copy_of(world.db, attachment) is None  # not ready yet

    # Attachments are stripped, not scanned: no identity strings are sent.
    assert queued[-1]["args"] == [str(copy.id), None]
    file_tasks.process_review_copy.run(*queued[-1]["args"])
    world.db.expire_all()
    attachment = await world.db.get(File, attachment_id)

    copy = await author_copy_of(world.db, attachment)
    assert copy.anon_status == AnonStatus.CLEAN
    stored = objects[copy.storage_key]
    assert check_pdf(stored) == []
    assert REVIEWER_CANARY.encode() not in fitz.open(stream=stored).tobytes(expand=255)
    assert "Comments on the methods section" in fitz.open(stream=stored)[0].get_text()


async def test_an_image_only_attachment_is_stripped_and_clean(world, objects, queued):
    attachment = await _upload_attachment(world, queued, _image_only_pdf())
    attachment_id = attachment.id

    file_tasks.process_review_copy.run(*queued[-1]["args"])
    world.db.expire_all()

    copy = await author_copy_of(world.db, await world.db.get(File, attachment_id))
    assert copy.anon_status == AnonStatus.CLEAN  # no scan, so no NOT_SCANNED


async def test_an_attachment_that_cannot_be_stripped_has_no_author_copy(
    world, objects, queued
):
    attachment = await _upload_attachment(world, queued, b"%PDF-1.7 broken")
    attachment_id = attachment.id

    file_tasks.process_review_copy.run(*queued[-1]["args"])
    world.db.expire_all()
    attachment = await world.db.get(File, attachment_id)

    assert await author_copy_of(world.db, attachment) is None
    assert (await _derived(world, attachment)).anon_status == AnonStatus.FAILED
    failed = await _events(world.db, "files.review_copy.failed")
    assert [e.payload["source_file_id"] for e in failed] == [str(attachment_id)]


async def test_other_uploads_get_no_derived_copy(world, objects, queued):
    reviewer = await world.user("reviewer@example.org")
    upload = await FileService(world.db).add_file(
        manuscript=world.manuscript,
        version=world.version,
        stage=FileStage.DECISION_ATTACHMENT,
        data=_pdf("Decision"),
        original_filename="letter.pdf",
        uploaded_by=reviewer.id,
    )
    await world.db.commit()

    assert await _derived(world, upload) is None
    assert queued == []


async def _stripped_copy_of(world, attachment, status=AnonStatus.CLEAN) -> File:
    copy = File(
        id=uuid.uuid4(),
        manuscript_id=attachment.manuscript_id,
        version_id=attachment.version_id,
        stage=FileStage.REVIEW_ATTACHMENT,
        storage_key=f"journals/{world.journal.id}/{uuid.uuid4()}",
        original_filename="review-attachment.pdf",
        media_type="application/pdf",
        derived_from_id=attachment.id,
        anon_status=status,
    )
    world.db.add(copy)
    await world.db.commit()
    return copy


@pytest.fixture
def decision_sent(monkeypatch):
    """Stand in for `decisions`: say a decision including the file was sent."""
    asked = []

    async def sent(db, file):
        asked.append(file.id)
        return True

    monkeypatch.setattr(access, "_decision_sent_check", None)
    access.register_decision_sent(sent)
    return asked


async def test_authors_get_no_attachment_before_a_decision(world, client):
    attachment = world.files[FileStage.REVIEW_ATTACHMENT]
    copy = await _stripped_copy_of(world, attachment)
    world.current = world.author

    for file in (attachment, copy):
        response = await client.get(f"/files/{file.id}/download")
        assert response.status_code == 404


async def test_after_a_decision_authors_get_the_stripped_copy_only(
    world, client, decision_sent
):
    attachment = world.files[FileStage.REVIEW_ATTACHMENT]
    copy = await _stripped_copy_of(world, attachment)
    world.current = world.author

    assert (await client.get(f"/files/{copy.id}/download")).status_code == 200
    assert (await client.get(f"/files/{attachment.id}/download")).status_code == 404
    # decisions is asked about the reviewer's upload the copy was made from
    assert decision_sent == [attachment.id]


@pytest.mark.parametrize("status", [AnonStatus.PENDING, AnonStatus.FAILED])
async def test_authors_never_get_an_unfinished_copy(
    world, client, decision_sent, status
):
    copy = await _stripped_copy_of(
        world, world.files[FileStage.REVIEW_ATTACHMENT], status
    )
    world.current = world.author

    assert (await client.get(f"/files/{copy.id}/download")).status_code == 404


async def test_staff_get_the_reviewer_upload(world, client):
    world.current = await world.user("editor@example.org", R.ASSOCIATE_EDITOR)
    attachment = world.files[FileStage.REVIEW_ATTACHMENT]

    assert (await client.get(f"/files/{attachment.id}/download")).status_code == 200


async def test_decision_attachments_follow_the_decision_callback(
    world, client, decision_sent
):
    world.current = world.author
    letter = world.files[FileStage.DECISION_ATTACHMENT]

    assert (await client.get(f"/files/{letter.id}/download")).status_code == 200
    assert decision_sent == [letter.id]
