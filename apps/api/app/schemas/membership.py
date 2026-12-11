import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr

from app.models.journal_membership import RoleEnum


class StaffUser(BaseModel):
    """The person behind a staff membership, as shown to journal staff."""

    id: uuid.UUID
    full_name: str
    email: EmailStr
    affiliation: str | None

    model_config = {"from_attributes": True}


class MembershipResponse(BaseModel):
    id: uuid.UUID
    user: StaffUser
    role: RoleEnum
    created_at: datetime

    model_config = {"from_attributes": True}


class MembershipCreate(BaseModel):
    """Add a registered user to a journal's staff."""

    email: EmailStr
    role: RoleEnum
