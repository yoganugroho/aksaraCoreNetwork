"""files event types (SPEC-files R2). Ids and listed values only."""

from app.events.registry import UUID, enum_of, register_event_type
from app.files.access import ViewerRole
from app.models.file import FileStage

FILE_UPLOADED = "files.file.uploaded"
# Every download is recorded (decision 2), also showing a reviewer opened it
FILE_DOWNLOADED = "files.file.downloaded"

register_event_type(
    FILE_UPLOADED,
    {"file_id": UUID, "version_id": UUID, "stage": enum_of(*FileStage)},
)
register_event_type(
    FILE_DOWNLOADED, {"file_id": UUID, "viewer_role": enum_of(*ViewerRole)}
)

# Review copies (R4): a strip or check that failed, so an editor is told,
# and an editor's confirmation that releases a double-blind copy.
REVIEW_COPY_FAILED = "files.review_copy.failed"
REVIEW_COPY_CONFIRMED = "files.review_copy.confirmed"

register_event_type(REVIEW_COPY_FAILED, {"file_id": UUID, "source_file_id": UUID})
register_event_type(REVIEW_COPY_CONFIRMED, {"file_id": UUID})
