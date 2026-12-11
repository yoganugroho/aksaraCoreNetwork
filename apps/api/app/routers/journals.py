import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import (
    CurrentUser,
    JournalAccess,
    require_journal_role,
    require_platform_role,
)
from app.demo.guards import demo_protected, is_demo_journal
from app.models.journal_membership import RoleEnum
from app.models.user import User
from app.repositories.membership_repository import MembershipRepository
from app.schemas.journal import (
    JournalCreate,
    JournalResponse,
    JournalUpdate,
    MyJournalResponse,
)
from app.services.journal_service import JournalService

router = APIRouter(prefix="/journals", tags=["journals"])

# Journal review_guidelines are injected into AI reviewer prompts, so writes
# are tightly scoped: only platform admins create or delete journals, and a
# journal's own manager may edit it (SPEC-journal-access R3).
JournalAdmin = Annotated[User, Depends(require_platform_role(RoleEnum.SUPER_ADMIN))]
JournalEditor = Annotated[
    JournalAccess, Depends(require_journal_role(RoleEnum.JOURNAL_MANAGER))
]


def get_journal_service(db: AsyncSession = Depends(get_db)) -> JournalService:
    return JournalService(db)


@router.get("", response_model=list[JournalResponse])
async def get_all_journals(
    current_user: CurrentUser,
    service: JournalService = Depends(get_journal_service),
) -> Sequence[JournalResponse]:
    """Get all journals."""
    return await service.get_all()


@router.get("/mine", response_model=list[MyJournalResponse])
async def get_my_journals(
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> list[MyJournalResponse]:
    """Journals where the current user holds any role, with those roles."""
    by_journal: dict[uuid.UUID, MyJournalResponse] = {}
    for m in await MembershipRepository(db).list_for_user(current_user.id):
        entry = by_journal.setdefault(
            m.journal_id,
            MyJournalResponse(
                journal=JournalResponse.model_validate(m.journal), roles=[]
            ),
        )
        entry.roles.append(m.role)
    for entry in by_journal.values():
        entry.roles.sort(key=lambda r: r.value)
    return list(by_journal.values())


# Must stay below /mine, or "mine" is parsed as a journal_id.
@router.get("/{journal_id}", response_model=JournalResponse)
async def get_journal(
    journal_id: uuid.UUID,
    current_user: CurrentUser,
    service: JournalService = Depends(get_journal_service),
) -> JournalResponse:
    """Get a specific journal by ID."""
    return await service.get_by_id(journal_id)


@router.post("", response_model=JournalResponse, status_code=status.HTTP_201_CREATED)
async def create_journal(
    request: JournalCreate,
    current_user: JournalAdmin,
    service: JournalService = Depends(get_journal_service),
) -> JournalResponse:
    """Create a new journal, optionally naming its first manager."""
    return await service.create(request, added_by=current_user)


@router.put("/{journal_id}", response_model=JournalResponse)
async def update_journal(
    journal_id: uuid.UUID,
    request: JournalUpdate,
    access: JournalEditor,
    service: JournalService = Depends(get_journal_service),
) -> JournalResponse:
    """Update a journal."""
    return await service.update(journal_id, request, actor=access.user)


@router.delete("/{journal_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_journal(
    journal_id: uuid.UUID,
    current_user: JournalAdmin,
    service: JournalService = Depends(get_journal_service),
) -> None:
    """Delete a journal."""
    if is_demo_journal(journal_id):
        raise demo_protected("The sample journal can't be deleted in the demo.")
    await service.delete(journal_id)
