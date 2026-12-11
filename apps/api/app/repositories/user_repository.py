"""
User Repository — all database queries for the users table.
No business logic here, only DB access.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User


class UserRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        result = await self.db.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()

    async def get_by_orcid(self, orcid_id: str) -> User | None:
        result = await self.db.execute(select(User).where(User.orcid_id == orcid_id))
        return result.scalar_one_or_none()

    async def get_by_email(self, email: str) -> User | None:
        result = await self.db.execute(select(User).where(User.email == email.lower()))
        return result.scalar_one_or_none()

    async def create(
        self,
        email: str,
        hashed_password: str,
        full_name: str,
        affiliation: str | None = None,
    ) -> User:
        user = User(
            email=email.lower(),
            hashed_password=hashed_password,
            full_name=full_name,
            affiliation=affiliation,
            expertise_keywords=[],
            is_verified=False,
            is_active=True,
        )
        self.db.add(user)
        await self.db.flush()  # get the generated id without committing
        await self.db.refresh(user)
        return user
