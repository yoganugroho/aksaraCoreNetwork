import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr

from app.models.journal_membership import RoleEnum


class UserRead(BaseModel):
    """Public user info returned after registration."""

    id: uuid.UUID
    email: EmailStr
    full_name: str
    is_verified: bool
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class MembershipSummary(BaseModel):
    """One journal role of the current user."""

    journal_id: uuid.UUID
    journal_name: str
    journal_short_name: str
    role: RoleEnum


class UserMe(BaseModel):
    """Extended user info returned by GET /auth/me."""

    id: uuid.UUID
    email: EmailStr
    full_name: str
    orcid_id: str | None
    affiliation: str | None
    expertise_keywords: list[str]
    is_verified: bool
    is_active: bool
    created_at: datetime
    # The web interface language chosen (tasks/web-i18n L4); None is English
    ui_language: str | None = None
    # Platform roles from journal_memberships (e.g. SUPER_ADMIN), so the UI
    # can hide actions the API would reject with 403.
    roles: list[RoleEnum] = []
    # Journal-scoped roles, so the UI can show per-journal actions.
    memberships: list[MembershipSummary] = []

    model_config = {"from_attributes": True}
