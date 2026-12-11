from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr

from app.models.journal_membership import RoleEnum


class JournalBase(BaseModel):
    name: str
    scope: str | None = None
    review_guidelines: str | None = None


class JournalCreate(JournalBase):
    # Registered user who becomes the journal's first JOURNAL_MANAGER.
    manager_email: EmailStr | None = None


class JournalUpdate(BaseModel):
    name: str | None = None
    scope: str | None = None
    review_guidelines: str | None = None


class JournalResponse(JournalBase):
    id: UUID

    model_config = ConfigDict(from_attributes=True)


class MyJournalResponse(BaseModel):
    """A journal where the current user holds roles, and which ones."""

    journal: JournalResponse
    roles: list[RoleEnum]
