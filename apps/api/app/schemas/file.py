"""
File responses (SPEC-files R3, R5). One schema per viewer, each an allowlist:
only staff and authors see the original file name; the reviewer view has
the generated name, size and type and nothing else.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.file import AnonStatus, FileComponent, FileStage


class StaffFileView(BaseModel):
    id: uuid.UUID
    version_number: int
    stage: FileStage
    component: FileComponent | None
    original_filename: str
    # The generated download name
    filename: str
    size_bytes: int | None
    media_type: str | None
    sha256: str | None
    uploaded_by: uuid.UUID | None
    anon_status: AnonStatus | None
    # Review copies: the scan report (hits with excerpts, pages without
    # text) or the error, and who released the copy
    anon_report: dict | None
    confirmed_by: uuid.UUID | None
    confirmed_at: datetime | None
    frozen_at: datetime | None
    created_at: datetime


class AuthorFileView(BaseModel):
    id: uuid.UUID
    version_number: int
    stage: FileStage
    component: FileComponent | None
    original_filename: str
    filename: str
    size_bytes: int | None
    media_type: str | None
    created_at: datetime


class ReviewerFileView(BaseModel):
    """Used by `peer-review`. Nothing that names or traces the authors."""

    id: uuid.UUID
    filename: str
    size_bytes: int | None
    media_type: str | None


class ConfirmReviewCopy(BaseModel):
    # Required when the scan found hits or pages it couldn't read
    acknowledge_warnings: bool = False


class DownloadLink(BaseModel):
    url: str
    # The name the browser saves under
    filename: str
    expires_at: datetime
