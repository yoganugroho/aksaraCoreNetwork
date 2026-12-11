"""
Allowed upload types and sizes per stage (SPEC-files R2), kept as data.

The type comes from the file's first bytes (libmagic), never its name or the
browser's Content-Type. REVIEW_COPY has no entry: it is never uploaded.
"""

from __future__ import annotations

from dataclasses import dataclass

import magic

from app.models.file import FileStage

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CSV = "text/csv"
PNG = "image/png"
JPEG = "image/jpeg"
ZIP = "application/zip"

LABELS = {
    PDF: "PDF",
    DOCX: "DOCX",
    XLSX: "XLSX",
    CSV: "CSV",
    PNG: "PNG",
    JPEG: "JPEG",
    ZIP: "ZIP",
}

EXTENSIONS = {
    PDF: "pdf",
    DOCX: "docx",
    XLSX: "xlsx",
    CSV: "csv",
    PNG: "png",
    JPEG: "jpg",
    ZIP: "zip",
}

# libmagic reports a CSV file as plain text
_DETECTED_AS = {"text/plain": CSV}

MB = 1024 * 1024


@dataclass(frozen=True)
class UploadRule:
    media_types: frozenset[str]
    max_bytes: int


UPLOAD_RULES: dict[FileStage, UploadRule] = {
    FileStage.SUBMISSION: UploadRule(frozenset({PDF, DOCX}), 50 * MB),
    FileStage.SUPPLEMENT: UploadRule(
        frozenset({PDF, DOCX, XLSX, CSV, PNG, JPEG, ZIP}), 50 * MB
    ),
    FileStage.REVIEW_ATTACHMENT: UploadRule(frozenset({PDF}), 20 * MB),
    FileStage.DECISION_ATTACHMENT: UploadRule(frozenset({PDF}), 20 * MB),
    FileStage.COPYEDIT: UploadRule(frozenset({PDF, DOCX}), 50 * MB),
    FileStage.GALLEY: UploadRule(frozenset({PDF}), 50 * MB),
}


def detect_media_type(data: bytes) -> str:
    detected = magic.from_buffer(data[:8192], mime=True)
    return _DETECTED_AS.get(detected, detected)


def label(media_types: frozenset[str]) -> str:
    return ", ".join(sorted(LABELS.get(t, t) for t in media_types))
