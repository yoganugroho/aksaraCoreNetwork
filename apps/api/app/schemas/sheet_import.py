import uuid

from pydantic import BaseModel


class SheetIssueRow(BaseModel):
    row: int
    volume: int | None
    number: str | None
    year: int
    title: str | None
    issue_id: uuid.UUID | None  # set when the journal has the issue already
    articles: int


class SheetRowError(BaseModel):
    row: int
    column: str | None
    message: str


class SheetPreview(BaseModel):
    issues: list[SheetIssueRow]
    errors: list[SheetRowError]


class SheetImportDone(BaseModel):
    issue_ids: list[uuid.UUID]
