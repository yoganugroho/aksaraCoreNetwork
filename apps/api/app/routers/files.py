"""
File downloads and listings (SPEC-files R3, R5).

Every refusal is 404, so a file or manuscript id can't be probed. Downloads
stream through the API rather than a presigned storage link, so the
response can carry the generated file name on any storage (decided
2026-11-11: the bundled SeaweedFS rejects presigned links that set it).
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser
from app.core.security import (
    JWTError,
    create_file_download_token,
    decode_file_download_token,
)
from app.events import Actor, emit
from app.files.access import DOWNLOAD_TTL, ViewerRole, allowed_role, viewer_role
from app.files.events import FILE_DOWNLOADED
from app.files.review_copy import confirm_review_copy
from app.files.service import download_name
from app.models.file import File, FileStage
from app.models.manuscript import Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.user import User
from app.schemas.file import (
    AuthorFileView,
    ConfirmReviewCopy,
    DownloadLink,
    StaffFileView,
)
from app.services.storage_service import open_for_download
from app.submissions.service import problem

router = APIRouter(tags=["files"])

Db = Annotated[AsyncSession, Depends(get_db)]


def _not_found(what: str) -> HTTPException:
    return problem(404, "not-found", "Not Found", f"{what} not found.")


def _view(view, file: File, version_number: int):
    fields = {k: getattr(file, k) for k in view.model_fields if hasattr(file, k)}
    return view(
        **fields,
        version_number=version_number,
        filename=download_name(file, version_number),
    )


async def _manuscript_of(db: AsyncSession, file: File | None) -> Manuscript | None:
    """The file's manuscript; None for an article's own galley (files M2
    delta 2), which `publishing` serves, so these routes give 404."""
    if file is None or file.manuscript_id is None:
        return None
    return await db.get(Manuscript, file.manuscript_id)


@router.get("/files/{file_id}/download", response_model=DownloadLink)
async def download_file(
    file_id: uuid.UUID, current_user: CurrentUser, db: Db
) -> DownloadLink:
    """
    A link valid for 5 minutes that saves the file under a generated name.
    The link is an API path (relative to the API's base URL); fetching it
    streams the file. Each issued link is recorded as a download.
    """
    file = await db.get(File, file_id)
    manuscript = await _manuscript_of(db, file)
    role = manuscript and await allowed_role(db, current_user, file, manuscript)
    if not role:
        raise _not_found("File")

    version = await db.get(ManuscriptVersion, file.version_id)
    token = create_file_download_token(file.id, current_user.id, DOWNLOAD_TTL)
    emit(
        db,
        FILE_DOWNLOADED,
        journal_id=manuscript.journal_id,
        manuscript_id=manuscript.id,
        actor=Actor.user(current_user.id),
        payload={"file_id": file.id, "viewer_role": role},
    )
    await db.commit()
    return DownloadLink(
        url=f"/files/download/{token}",
        filename=download_name(file, version.number),
        expires_at=datetime.now(UTC) + DOWNLOAD_TTL,
    )


@router.get("/files/download/{token}", response_class=StreamingResponse)
async def stream_file(token: str, db: Db) -> StreamingResponse:
    """
    Stream a file from a link made by /files/{id}/download. Works without a
    session (a plain link), so access is checked again for the token's user.
    An expired, altered or foreign token, or lost access, is 404.
    """
    try:
        file_id, user_id = decode_file_download_token(token)
    except JWTError:
        raise _not_found("File") from None
    file = await db.get(File, file_id)
    user = await db.get(User, user_id)
    manuscript = await _manuscript_of(db, file)
    if not (manuscript and user and user.is_active) or not await allowed_role(
        db, user, file, manuscript
    ):
        raise _not_found("File")

    version = await db.get(ManuscriptVersion, file.version_id)
    name = download_name(file, version.number)
    chunks, length = await open_for_download(db, file.storage_key)
    headers = {
        "Content-Disposition": f'attachment; filename="{name}"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }
    if length is not None:
        headers["Content-Length"] = str(length)
    return StreamingResponse(
        chunks,
        media_type=file.media_type or "application/octet-stream",
        headers=headers,
    )


@router.get(
    "/manuscripts/{manuscript_id}/files",
    response_model=list[StaffFileView] | list[AuthorFileView],
)
async def list_manuscript_files(
    manuscript_id: uuid.UUID, current_user: CurrentUser, db: Db
) -> list[StaffFileView] | list[AuthorFileView]:
    """The files this viewer may download, in the schema of their role."""
    manuscript = await db.get(Manuscript, manuscript_id)
    role = manuscript and await viewer_role(db, current_user, manuscript)
    if role not in (ViewerRole.STAFF, ViewerRole.AUTHOR):
        raise _not_found("Manuscript")

    rows = await db.execute(
        select(File, ManuscriptVersion.number)
        .join(ManuscriptVersion, ManuscriptVersion.id == File.version_id)
        .where(File.manuscript_id == manuscript.id)
        .order_by(ManuscriptVersion.number, File.created_at, File.id)
    )
    view = StaffFileView if role == ViewerRole.STAFF else AuthorFileView
    items = []
    for file, number in rows.tuples():
        if not await allowed_role(db, current_user, file, manuscript, role):
            continue
        items.append(_view(view, file, number))
    return items


@router.post("/files/{file_id}/confirm-review-copy", response_model=StaffFileView)
async def confirm_review_copy_endpoint(
    file_id: uuid.UUID, body: ConfirmReviewCopy, current_user: CurrentUser, db: Db
) -> StaffFileView:
    """
    Release a double-blind review copy to reviewers (SPEC-files R4). Staff
    of the journal only; an author of the manuscript gets 404 like anyone
    else without access, whatever staff role they hold. When the scan found
    hits or pages without text, the request must acknowledge them.
    """
    file = await db.get(File, file_id)
    manuscript = await _manuscript_of(db, file)
    if (
        not manuscript
        or file.stage != FileStage.REVIEW_COPY
        or await viewer_role(db, current_user, manuscript) != ViewerRole.STAFF
    ):
        raise _not_found("Review copy")

    await confirm_review_copy(db, file, current_user.id, body.acknowledge_warnings)
    await db.commit()
    version = await db.get(ManuscriptVersion, file.version_id)
    return _view(StaffFileView, file, version.number)
