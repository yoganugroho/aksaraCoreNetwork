import uuid
from collections.abc import Sequence

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.events import Actor, emit
from app.events.journal_access import MEMBERSHIP_ADDED
from app.journal_setup.service import has_public_content, update_settings
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.user import User
from app.repositories.journal_repository import JournalRepository
from app.repositories.user_repository import UserRepository
from app.schemas.journal import JournalCreate, JournalUpdate
from app.submissions.service import problem


class JournalService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = JournalRepository(db)

    async def get_all(self) -> Sequence[Journal]:
        return await self.repo.get_all()

    async def get_by_id(self, journal_id: uuid.UUID) -> Journal:
        journal = await self.repo.get_by_id(journal_id)
        if not journal:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Journal {journal_id} not found.",
            )
        return journal

    async def create(self, journal_in: JournalCreate, added_by: User) -> Journal:
        """Create a journal, optionally with its first manager, in one transaction."""
        manager = None
        if journal_in.manager_email:
            manager = await UserRepository(self.db).get_by_email(
                journal_in.manager_email
            )
            if manager is None:
                raise problem(
                    422,
                    "validation",
                    "Unknown Manager",
                    "No registered user has this email. Ask them to "
                    "register first, then try again.",
                )

        journal = await self.repo.create(journal_in)
        if manager is not None:
            membership = JournalMembership(
                id=uuid.uuid4(),
                user_id=manager.id,
                journal_id=journal.id,
                role=RoleEnum.JOURNAL_MANAGER,
                added_by_id=added_by.id,
            )
            self.db.add(membership)
            # SPEC-events R7: the same event as adding staff on the members page
            emit(
                self.db,
                MEMBERSHIP_ADDED,
                journal_id=journal.id,
                actor=Actor.user(added_by.id),
                payload={
                    "membership_id": membership.id,
                    "user_id": manager.id,
                    "role": RoleEnum.JOURNAL_MANAGER,
                },
            )
        await self.db.commit()
        await self.db.refresh(journal)
        return journal

    async def update(
        self, journal_id: uuid.UUID, journal_in: JournalUpdate, *, actor: User
    ) -> Journal:
        """The old PUT: fields left out or sent as null stay as they are."""
        journal = await self.get_by_id(journal_id)
        return await update_settings(
            self.db,
            journal,
            journal_in.model_dump(exclude_none=True),
            actor_id=actor.id,
        )

    async def delete(self, journal_id: uuid.UUID) -> None:
        journal = await self.get_by_id(journal_id)
        # Articles are never hard-deleted (m2-domain-model ground rule 3), and
        # manuscripts would fail the foreign key with a 500.
        if await has_public_content(self.db, journal.id):
            raise problem(
                409,
                "journal-has-content",
                "Journal Has Content",
                "This journal has submissions or published articles and can't be deleted.",
            )
        await self.repo.delete(journal)
        await self.db.commit()
