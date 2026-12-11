import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.journal import Journal
from app.schemas.journal import JournalCreate


class JournalRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_id(self, journal_id: uuid.UUID) -> Journal | None:
        result = await self.db.execute(select(Journal).where(Journal.id == journal_id))
        return result.scalar_one_or_none()

    async def get_all(self) -> Sequence[Journal]:
        result = await self.db.execute(
            select(Journal).order_by(Journal.created_at.desc())
        )
        return result.scalars().all()

    async def create(self, journal_in: JournalCreate) -> Journal:
        journal = Journal(
            name=journal_in.name,
            scope=journal_in.scope,
            review_guidelines=journal_in.review_guidelines,
        )
        self.db.add(journal)
        await self.db.flush()
        await self.db.refresh(journal)
        return journal

    async def delete(self, journal: Journal) -> None:
        await self.db.delete(journal)
        await self.db.flush()
