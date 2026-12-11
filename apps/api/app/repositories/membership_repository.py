import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, joinedload

from app.core.permissions import STAFF_ROLES
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum


class MembershipRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_staff(self, journal_id: uuid.UUID) -> Sequence[JournalMembership]:
        """Staff memberships of a journal with their users loaded (no lazy loads in async)."""
        result = await self.db.execute(
            select(JournalMembership)
            .options(joinedload(JournalMembership.user))
            .where(
                JournalMembership.journal_id == journal_id,
                JournalMembership.role.in_(STAFF_ROLES),
            )
            .order_by(JournalMembership.role, JournalMembership.created_at)
        )
        return result.scalars().all()

    async def list_for_user(self, user_id: uuid.UUID) -> Sequence[JournalMembership]:
        """A user's journal-scoped memberships, journals loaded, ordered by journal name."""
        result = await self.db.execute(
            select(JournalMembership)
            .join(Journal, Journal.id == JournalMembership.journal_id)
            .options(contains_eager(JournalMembership.journal))
            .where(JournalMembership.user_id == user_id)
            .order_by(Journal.name, JournalMembership.role)
        )
        return result.scalars().all()

    async def exists(
        self, user_id: uuid.UUID, journal_id: uuid.UUID, role: RoleEnum
    ) -> bool:
        result = await self.db.execute(
            select(JournalMembership.id).where(
                JournalMembership.user_id == user_id,
                JournalMembership.journal_id == journal_id,
                JournalMembership.role == role,
            )
        )
        return result.scalar_one_or_none() is not None

    async def add(
        self,
        user_id: uuid.UUID,
        journal_id: uuid.UUID,
        role: RoleEnum,
        added_by_id: uuid.UUID | None,
    ) -> JournalMembership:
        membership = JournalMembership(
            user_id=user_id, journal_id=journal_id, role=role, added_by_id=added_by_id
        )
        self.db.add(membership)
        await self.db.flush()
        return membership

    async def get(self, membership_id: uuid.UUID) -> JournalMembership | None:
        return await self.db.get(JournalMembership, membership_id)

    async def lock_managers(self, journal_id: uuid.UUID) -> list[uuid.UUID]:
        """
        Ids of the journal's JOURNAL_MANAGER rows, locked FOR UPDATE until the
        transaction ends, so two concurrent removals can't both see "one
        manager left" and leave the journal with none.
        """
        result = await self.db.execute(
            select(JournalMembership.id)
            .where(
                JournalMembership.journal_id == journal_id,
                JournalMembership.role == RoleEnum.JOURNAL_MANAGER,
            )
            .with_for_update()
        )
        return list(result.scalars().all())

    async def delete(self, membership: JournalMembership) -> None:
        await self.db.delete(membership)
        await self.db.flush()
