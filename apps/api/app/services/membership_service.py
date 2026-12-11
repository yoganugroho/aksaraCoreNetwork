"""
Journal staff management (SPEC-journal-access R3, R4).

The router only checks that the caller is journal staff at all; which
staff role they may grant is decided here from app.core.permissions.
"""

import uuid
from collections.abc import Sequence

from fastapi import status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import JournalAccess
from app.core.permissions import STAFF_ROLES, can_manage_role
from app.demo.guards import demo_protected, is_demo_user
from app.events import Actor, emit
from app.events.journal_access import (
    MEMBERSHIP_ADDED,
    MEMBERSHIP_FORCE_REMOVED,
    MEMBERSHIP_REMOVED,
)
from app.models.journal_membership import JournalMembership, RoleEnum
from app.repositories.membership_repository import MembershipRepository
from app.repositories.user_repository import UserRepository
from app.schemas.membership import MembershipResponse, StaffUser
from app.submissions.service import problem


def _to_response(membership: JournalMembership, user=None) -> MembershipResponse:
    return MembershipResponse(
        id=membership.id,
        user=StaffUser.model_validate(user or membership.user),
        role=membership.role,
        created_at=membership.created_at,
    )


class MembershipService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = MembershipRepository(db)

    async def list_staff(self, access: JournalAccess) -> Sequence[MembershipResponse]:
        return [_to_response(m) for m in await self.repo.list_staff(access.journal.id)]

    async def add_staff(
        self, access: JournalAccess, email: str, role: RoleEnum
    ) -> MembershipResponse:
        if role not in STAFF_ROLES:
            raise problem(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "validation",
                "Not a Staff Role",
                "Only JOURNAL_MANAGER, EDITOR_IN_CHIEF and ASSOCIATE_EDITOR can be "
                "added here. Reviewers and authors join through invitations and "
                "submissions.",
            )
        if not can_manage_role(
            access.roles, role, is_platform_admin=access.is_platform_admin
        ):
            raise problem(
                status.HTTP_403_FORBIDDEN,
                "forbidden",
                "Forbidden",
                f"You can't add a {role.value} to this journal.",
            )

        user = await UserRepository(self.db).get_by_email(email)
        if user is None:
            raise problem(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "validation",
                "Unknown User",
                "No registered user has this email. Ask them to register first, "
                "then try again.",
            )

        duplicate = problem(
            status.HTTP_409_CONFLICT,
            "conflict",
            "Already a Member",
            f"{user.full_name} is already a {role.value} of this journal.",
        )
        if await self.repo.exists(user.id, access.journal.id, role):
            raise duplicate
        try:
            membership = await self.repo.add(
                user.id, access.journal.id, role, added_by_id=access.user.id
            )
            self._emit(MEMBERSHIP_ADDED, access, membership)
            await self.db.commit()
        except IntegrityError:
            # Lost a race with a concurrent add of the same role.
            await self.db.rollback()
            raise duplicate from None
        await self.db.refresh(membership)
        return _to_response(membership, user)

    async def remove_staff(
        self, access: JournalAccess, membership_id: uuid.UUID, *, force: bool = False
    ) -> None:
        """
        Remove a staff membership of this journal. The last JOURNAL_MANAGER
        can only be removed by a SUPER_ADMIN passing force; force from anyone
        else is ignored.
        """
        membership = await self.repo.get(membership_id)
        # Other journals' rows and reviewer/author rows don't exist as far as
        # this endpoint is concerned.
        if (
            membership is None
            or membership.journal_id != access.journal.id
            or membership.role not in STAFF_ROLES
        ):
            raise problem(
                status.HTTP_404_NOT_FOUND,
                "not-found",
                "Not Found",
                "Staff membership not found in this journal.",
            )
        if not can_manage_role(
            access.roles, membership.role, is_platform_admin=access.is_platform_admin
        ):
            raise problem(
                status.HTTP_403_FORBIDDEN,
                "forbidden",
                "Forbidden",
                f"You can't remove a {membership.role.value} from this journal.",
            )
        if is_demo_user(membership.user_id):
            raise demo_protected("Demo accounts can't be removed in the demo.")

        event_type = MEMBERSHIP_REMOVED
        if membership.role == RoleEnum.JOURNAL_MANAGER:
            managers = await self.repo.lock_managers(access.journal.id)
            if managers == [membership.id]:
                event_type = MEMBERSHIP_FORCE_REMOVED
            if managers == [membership.id] and not (force and access.is_platform_admin):
                # get_db rolls back on the way out, releasing the row locks.
                raise problem(
                    status.HTTP_409_CONFLICT,
                    "conflict",
                    "Last Manager",
                    "This is the journal's only manager. Add another manager "
                    "before removing this one.",
                )

        self._emit(event_type, access, membership)
        await self.repo.delete(membership)
        await self.db.commit()

    def _emit(
        self, type: str, access: JournalAccess, membership: JournalMembership
    ) -> None:
        emit(
            self.db,
            type,
            journal_id=access.journal.id,
            actor=Actor.user(access.user.id),
            payload={
                "membership_id": membership.id,
                "user_id": membership.user_id,
                "role": membership.role,
            },
        )
