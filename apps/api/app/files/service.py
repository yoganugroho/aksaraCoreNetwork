"""
The file service (SPEC-files R1-R3): the one way stage modules add, remove,
list and freeze manuscript files.

The caller owns the transaction. add_file uploads the object, then adds the
row and its event to the session; a rollback after that leaves an orphan
object under a neutral key, never a row without an object.
"""

from __future__ import annotations

import hashlib
import io
import uuid
from datetime import UTC, datetime

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.events import Actor, emit
from app.files import types as file_types
from app.files.events import FILE_UPLOADED
from app.models.file import File, FileComponent, FileStage
from app.models.manuscript import Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.services.storage_service import StorageService


def _problem(code: int, slug: str, title: str, detail: str) -> HTTPException:
    return HTTPException(
        status_code=code,
        detail={
            "type": f"https://aksara.science/errors/{slug}",
            "title": title,
            "status": code,
            "detail": detail,
        },
    )


# The author's files of a version. Submitting the version freezes them;
# review and decision attachments are added to the submitted version later.
_AUTHOR_STAGES = frozenset({FileStage.SUBMISSION, FileStage.SUPPLEMENT})


def _frozen() -> HTTPException:
    return _problem(
        status.HTTP_409_CONFLICT,
        "conflict",
        "Version Submitted",
        "This version has been submitted; its files can no longer change.",
    )


def storage_key(manuscript: Manuscript, file_id: uuid.UUID, filename: str) -> str:
    """Journal files: no user id, no file name. Personal files: today's key."""
    if manuscript.journal_id is not None:
        return f"journals/{manuscript.journal_id}/{file_id}"
    return f"manuscripts/{manuscript.owner_id}/{manuscript.id}/{filename}"


def download_name(file: File, version_number: int) -> str:
    """The neutral name a download saves under (R3): short file id, version,
    stage. The journal short name and manuscript number join it when
    journal-setup and submissions add them (decision 3)."""
    stage = file.stage.value.lower().replace("_", "-")
    ext = file_types.EXTENSIONS.get(file.media_type or "", "bin")
    return f"{file.id.hex[:8]}-v{version_number}-{stage}.{ext}"


# The largest file any stage accepts; check_upload applies the exact limit.
MAX_UPLOAD_BYTES = max(r.max_bytes for r in file_types.UPLOAD_RULES.values())


async def read_upload(file: UploadFile, max_bytes: int = MAX_UPLOAD_BYTES) -> bytes:
    """The upload's bytes, or a 413 problem before a too-large file is loaded
    into memory (security review M3). Starlette has already spooled the body
    to disk, so its size is known; without one, read at most one byte past
    the limit."""
    too_large = _problem(
        status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        "file-too-large",
        "File Too Large",
        f"The file is larger than {max_bytes // file_types.MB} MB.",
    )
    if file.size is not None and file.size > max_bytes:
        raise too_large
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise too_large
    return data


def check_upload(
    stage: FileStage, data: bytes, only: frozenset[str] | None = None
) -> str:
    """The detected media type, or a 413/415 problem. `only` narrows the table."""
    rule = file_types.UPLOAD_RULES.get(stage)
    if rule is None:
        raise ValueError(f"{stage.value} files are not uploaded")
    if len(data) > rule.max_bytes:
        raise _problem(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "file-too-large",
            "File Too Large",
            f"The file is larger than {rule.max_bytes // file_types.MB} MB.",
        )
    allowed = rule.media_types if only is None else rule.media_types & only
    media_type = file_types.detect_media_type(data)
    if media_type not in allowed:
        raise _problem(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "unsupported-file",
            "Unsupported File Type",
            f"Accepted here: {file_types.label(allowed)}. "
            "The type is read from the file's content, not its name.",
        )
    return media_type


class FileService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self._storage: StorageService | None = None

    @property
    def storage(self) -> StorageService:
        if self._storage is None:
            self._storage = StorageService()
        return self._storage

    async def create_version(
        self, manuscript: Manuscript, number: int
    ) -> ManuscriptVersion:
        version = ManuscriptVersion(
            id=uuid.uuid4(), manuscript_id=manuscript.id, number=number
        )
        self.db.add(version)
        # Explicit flushes keep insert order: these models have no
        # relationship(), and files refers to itself (derived_from_id).
        await self.db.flush()
        return version

    async def add_file(
        self,
        *,
        manuscript: Manuscript,
        version: ManuscriptVersion,
        stage: FileStage,
        data: bytes,
        original_filename: str,
        uploaded_by: uuid.UUID,
        component: FileComponent | None = None,
        only_media_types: frozenset[str] | None = None,
    ) -> File:
        if stage == FileStage.REVIEW_COPY:
            raise ValueError("REVIEW_COPY files are made by create_review_copy")
        if component is not None and stage != FileStage.SUBMISSION:
            raise ValueError("component is only for SUBMISSION files")
        if version.manuscript_id != manuscript.id:
            raise ValueError("the version belongs to another manuscript")
        if stage in _AUTHOR_STAGES and version.submitted_at is not None:
            raise _frozen()
        media_type = check_upload(stage, data, only_media_types)

        file_id = uuid.uuid4()
        key = storage_key(manuscript, file_id, original_filename)
        await run_in_threadpool(self.storage.upload, key, io.BytesIO(data), media_type)
        file = File(
            id=file_id,
            manuscript_id=manuscript.id,
            version_id=version.id,
            stage=stage,
            component=component,
            storage_key=key,
            original_filename=original_filename,
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=media_type,
            uploaded_by=uploaded_by,
        )
        self.db.add(file)
        await self.db.flush()
        emit(
            self.db,
            FILE_UPLOADED,
            journal_id=manuscript.journal_id,
            manuscript_id=manuscript.id,
            actor=Actor.user(uploaded_by),
            payload={"file_id": file.id, "version_id": version.id, "stage": stage},
        )
        if stage == FileStage.REVIEW_ATTACHMENT:
            # Authors only ever get a stripped copy of a reviewer's upload
            # (R4). Imported here: review_copy builds on this module.
            from app.files.review_copy import create_attachment_copy

            await create_attachment_copy(self.db, file)
        return file

    async def add_article_galley(
        self,
        *,
        journal_id: uuid.UUID,
        article_id: uuid.UUID,
        data: bytes,
        original_filename: str,
        uploaded_by: uuid.UUID,
    ) -> File:
        """The galley of an article with no manuscript (files M2 delta 2): a
        hand-entered or imported back-catalogue article. Same type checks and
        key scheme as any journal file. No `files.file.uploaded` event: that
        event names a version, which this file has none of; `publishing`
        records the article instead."""
        media_type = check_upload(FileStage.GALLEY, data)
        file_id = uuid.uuid4()
        key = f"journals/{journal_id}/{file_id}"
        await run_in_threadpool(self.storage.upload, key, io.BytesIO(data), media_type)
        file = File(
            id=file_id,
            article_id=article_id,
            stage=FileStage.GALLEY,
            storage_key=key,
            original_filename=original_filename,
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=media_type,
            uploaded_by=uploaded_by,
        )
        self.db.add(file)
        await self.db.flush()
        return file

    async def remove_file(self, file: File) -> None:
        """Remove a draft file's row. The stored object is kept (R1)."""
        version = await self.db.get(ManuscriptVersion, file.version_id)
        if file.frozen_at is not None or (version and version.submitted_at):
            raise _frozen()
        await self.db.delete(file)
        await self.db.flush()

    async def list_files(
        self,
        manuscript_id: uuid.UUID,
        *,
        version_id: uuid.UUID | None = None,
        stage: FileStage | None = None,
    ) -> list[File]:
        query = select(File).where(File.manuscript_id == manuscript_id)
        if version_id is not None:
            query = query.where(File.version_id == version_id)
        if stage is not None:
            query = query.where(File.stage == stage)
        rows = await self.db.execute(query.order_by(File.created_at, File.id))
        return list(rows.scalars())

    async def freeze_version(self, version: ManuscriptVersion) -> None:
        """Called by `submissions` on submit. After this nothing is removed."""
        now = datetime.now(UTC)
        if version.submitted_at is None:
            version.submitted_at = now
        for file in await self.list_files(version.manuscript_id, version_id=version.id):
            if file.frozen_at is None:
                file.frozen_at = now
        await self.db.flush()
