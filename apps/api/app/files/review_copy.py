"""
Review copies (SPEC-files R4): the copy of a manuscript that reviewers get.

create_review_copy adds the REVIEW_COPY row in the caller's transaction.
In single-blind the copy is the source PDF itself (same stored object) and
is releasable at once. In double-blind the row starts PENDING; once the
caller commits, a task on the `files` queue strips the metadata, checks
nothing is left, scans the text for the contributors' identity strings and
stores the stripped PDF. The copy is releasable only after a staff member
who isn't an author confirms it (confirm_review_copy). Anything that can't
be stripped and checked ends FAILED: nothing is stored or downloadable, and
an event tells the editors.

The identity strings come from the caller (`submissions` reads the
contributors); they travel with the task and are never logged or stored,
except in the excerpts of the scan report that staff read.

Reviewer attachments (F7) go through the same task: every REVIEW_ATTACHMENT
upload gets a derived copy, stripped and checked but not scanned, in both
blind modes (reviewer anonymity). Authors only ever get that copy
(author_copy_of); CLEAN on it means the strip and check passed.
"""

from __future__ import annotations

import hashlib
import io
import logging
import uuid
from dataclasses import asdict
from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import event as sa_event
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.events import Actor, emit
from app.files.events import REVIEW_COPY_CONFIRMED, REVIEW_COPY_FAILED
from app.files.identity_scan import Identity, scan_pdf
from app.files.pdf_anonymize import PdfAnonymizeError, check_pdf, strip_pdf
from app.files.service import _problem, storage_key
from app.files.types import PDF
from app.models.file import AnonStatus, File, FileStage
from app.models.journal import BlindMode
from app.models.manuscript import Manuscript
from app.services.storage_service import StorageService

logger = logging.getLogger(__name__)


# What a review copy can be made from: the manuscript, or a PDF supplement.
_SOURCE_STAGES = frozenset({FileStage.SUBMISSION, FileStage.SUPPLEMENT})
# Statuses an editor can confirm; HITS and NOT_SCANNED need acknowledging.
_CONFIRMABLE = frozenset({AnonStatus.CLEAN, AnonStatus.HITS, AnonStatus.NOT_SCANNED})
_WARNINGS = frozenset({AnonStatus.HITS, AnonStatus.NOT_SCANNED})

# The neutral name a reviewer's stripped attachment is listed under
ATTACHMENT_COPY_NAME = "review-attachment.pdf"

# session.info key: (file id, identity pairs or None) to queue after commit
_PENDING = "files.pending_review_copies"


def is_releasable(file: File) -> bool:
    """May reviewers get this file? Asked by peer-review before invitations
    and before every reviewer download."""
    if file.stage != FileStage.REVIEW_COPY:
        return False
    if file.anon_status == AnonStatus.NOT_REQUIRED:
        return True
    return file.anon_status in _CONFIRMABLE and file.confirmed_at is not None


async def create_review_copy(
    db: AsyncSession,
    source: File,
    blind_mode: BlindMode,
    identities: list[Identity],
) -> File:
    """Add the review copy of `source`. The caller commits; double-blind
    processing is queued only then, so a rollback leaves nothing behind."""
    if source.stage not in _SOURCE_STAGES:
        raise ValueError(f"no review copy is made from a {source.stage.value} file")
    if source.media_type != PDF:
        raise _problem(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "unsupported-file",
            "Unsupported File Type",
            "A review copy is always a PDF. Upload a PDF of the manuscript for review.",
        )
    manuscript = await db.get(Manuscript, source.manuscript_id)
    if manuscript.journal_id is None:
        raise ValueError("personal-mode manuscripts have no review copies")

    copy_id = uuid.uuid4()
    copy = File(
        id=copy_id,
        manuscript_id=source.manuscript_id,
        version_id=source.version_id,
        stage=FileStage.REVIEW_COPY,
        original_filename=source.original_filename,
        media_type=PDF,
        derived_from_id=source.id,
    )
    if blind_mode == BlindMode.SINGLE_BLIND:
        # The source itself; stored objects of a version are never deleted.
        copy.storage_key = source.storage_key
        copy.size_bytes = source.size_bytes
        copy.sha256 = source.sha256
        copy.anon_status = AnonStatus.NOT_REQUIRED
    else:
        copy.storage_key = storage_key(manuscript, copy_id, "")
        copy.anon_status = AnonStatus.PENDING
        db.info.setdefault(_PENDING, []).append(
            (str(copy_id), [[i.kind, i.value] for i in identities])
        )
    db.add(copy)
    await db.flush()
    return copy


async def create_attachment_copy(db: AsyncSession, attachment: File) -> File:
    """The stripped copy of a reviewer's upload, PENDING until the task runs.
    Called by FileService.add_file for every REVIEW_ATTACHMENT. Neither the
    reviewer's id nor their file name is copied onto it."""
    manuscript = await db.get(Manuscript, attachment.manuscript_id)
    copy_id = uuid.uuid4()
    copy = File(
        id=copy_id,
        manuscript_id=attachment.manuscript_id,
        version_id=attachment.version_id,
        stage=FileStage.REVIEW_ATTACHMENT,
        storage_key=storage_key(manuscript, copy_id, ATTACHMENT_COPY_NAME),
        original_filename=ATTACHMENT_COPY_NAME,
        media_type=PDF,
        derived_from_id=attachment.id,
        anon_status=AnonStatus.PENDING,
    )
    db.add(copy)
    # None: strip and check only; there are no author strings to look for.
    db.info.setdefault(_PENDING, []).append((str(copy_id), None))
    await db.flush()
    return copy


async def author_copy_of(db: AsyncSession, attachment: File) -> File | None:
    """The copy of a reviewer's attachment an author may get, or None while
    it is being made or when the strip failed (an event told the editors)."""
    rows = await db.execute(
        select(File).where(
            File.derived_from_id == attachment.id,
            File.stage == FileStage.REVIEW_ATTACHMENT,
            File.anon_status == AnonStatus.CLEAN,
        )
    )
    return rows.scalars().first()


@sa_event.listens_for(Session, "after_commit")
def _queue_after_commit(session: Session) -> None:
    from app.workers.file_tasks import process_review_copy

    for file_id, identities in session.info.pop(_PENDING, []):
        try:
            process_review_copy.apply_async(
                args=[file_id, identities],
                # Logs show the file id only, never the identity strings.
                argsrepr=repr((file_id,)),
                kwargsrepr="{}",
            )
        except Exception:
            # The row is committed and stays PENDING, which staff can see.
            logger.exception("Could not queue review copy %s", file_id)


@sa_event.listens_for(Session, "after_rollback")
def _drop_after_rollback(session: Session) -> None:
    session.info.pop(_PENDING, None)


def process_review_copy(
    db: Session,
    file_id: uuid.UUID,
    identities: list[Identity] | None,
    storage: StorageService,
) -> None:
    """Strip, check and scan a PENDING copy, then commit its outcome; with
    identities None (a reviewer attachment) there is no scan. A copy that
    isn't PENDING (a task delivered twice) is left alone. Storage errors
    raise, leaving the copy PENDING for the task's retry."""
    copy = db.get(File, file_id, with_for_update=True)
    if copy is None or copy.anon_status != AnonStatus.PENDING:
        return
    source = db.get(File, copy.derived_from_id)
    original = storage.download_to_bytes(source.storage_key)
    try:
        stripped = strip_pdf(original)
        left = check_pdf(stripped)
        if left:
            raise PdfAnonymizeError(f"The strip left: {', '.join(left)}.")
        result = None if identities is None else scan_pdf(stripped, identities)
    except PdfAnonymizeError as exc:
        copy.anon_status = AnonStatus.FAILED
        copy.anon_report = {"error": str(exc)}
        manuscript = db.get(Manuscript, copy.manuscript_id)
        emit(
            db,
            REVIEW_COPY_FAILED,
            journal_id=manuscript.journal_id,
            manuscript_id=manuscript.id,
            actor=Actor.system(),
            payload={"file_id": copy.id, "source_file_id": source.id},
        )
        db.commit()
        return

    storage.upload(copy.storage_key, io.BytesIO(stripped), PDF)
    copy.size_bytes = len(stripped)
    copy.sha256 = hashlib.sha256(stripped).hexdigest()
    if result is None:
        copy.anon_status = AnonStatus.CLEAN
    else:
        copy.anon_status = AnonStatus(result.status)
        copy.anon_report = {
            "hits": [asdict(hit) for hit in result.hits],
            "pages_without_text": result.pages_without_text,
        }
    db.commit()


async def confirm_review_copy(
    db: AsyncSession, copy: File, user_id: uuid.UUID, acknowledge_warnings: bool
) -> File:
    """Release a double-blind copy. The caller has checked the user is staff
    of the journal and not an author. Confirming again changes nothing."""
    if copy.confirmed_at is not None:
        return copy
    if copy.anon_status not in _CONFIRMABLE:
        raise _problem(
            status.HTTP_409_CONFLICT,
            "conflict",
            "Review Copy Not Confirmable",
            {
                AnonStatus.PENDING: "The review copy is still being prepared.",
                AnonStatus.FAILED: "The review copy failed; the author must upload "
                "a new file.",
                AnonStatus.NOT_REQUIRED: "Single-blind review copies need no "
                "confirmation.",
            }.get(copy.anon_status, "This review copy can't be confirmed."),
        )
    if copy.anon_status in _WARNINGS and not acknowledge_warnings:
        raise _problem(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "review-copy-warnings",
            "Warnings Not Acknowledged",
            "The scan found identity strings or pages it couldn't read. Read the "
            "report, then confirm with acknowledge_warnings.",
        )
    manuscript = await db.get(Manuscript, copy.manuscript_id)
    copy.confirmed_by = user_id
    copy.confirmed_at = datetime.now(UTC)
    emit(
        db,
        REVIEW_COPY_CONFIRMED,
        journal_id=manuscript.journal_id,
        manuscript_id=manuscript.id,
        actor=Actor.user(user_id),
        payload={"file_id": copy.id},
    )
    await db.flush()
    return copy
