import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import JournalAccess, require_journal_role
from app.models.journal_membership import RoleEnum
from app.schemas.membership import MembershipCreate, MembershipResponse
from app.services.membership_service import MembershipService

router = APIRouter(prefix="/journals/{journal_id}/members", tags=["journal-members"])

StaffViewer = Annotated[
    JournalAccess,
    Depends(
        require_journal_role(
            RoleEnum.JOURNAL_MANAGER,
            RoleEnum.EDITOR_IN_CHIEF,
            RoleEnum.ASSOCIATE_EDITOR,
        )
    ),
]
# Anyone who may grant at least one staff role; the service checks the
# specific role against the permission table.
StaffGranter = Annotated[
    JournalAccess,
    Depends(require_journal_role(RoleEnum.JOURNAL_MANAGER, RoleEnum.EDITOR_IN_CHIEF)),
]


def get_membership_service(db: AsyncSession = Depends(get_db)) -> MembershipService:
    return MembershipService(db)


@router.get("", response_model=list[MembershipResponse])
async def list_members(
    access: StaffViewer,
    service: MembershipService = Depends(get_membership_service),
) -> Sequence[MembershipResponse]:
    """Staff of this journal. Authors and reviewers are not listed here."""
    return await service.list_staff(access)


@router.post("", response_model=MembershipResponse, status_code=status.HTTP_201_CREATED)
async def add_member(
    request: MembershipCreate,
    access: StaffGranter,
    service: MembershipService = Depends(get_membership_service),
) -> MembershipResponse:
    """Add a registered user to this journal's staff."""
    return await service.add_staff(access, request.email, request.role)


@router.delete("/{membership_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    membership_id: uuid.UUID,
    access: StaffGranter,
    force: bool = False,
    service: MembershipService = Depends(get_membership_service),
) -> None:
    """
    Remove someone from this journal's staff. Removing the last manager is
    refused unless a platform admin passes force=true.
    """
    await service.remove_staff(access, membership_id, force=force)
