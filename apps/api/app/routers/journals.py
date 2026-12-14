import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import (
    CurrentUser,
    JournalAccess,
    require_journal_role,
    require_platform_role,
)
from app.core.permissions import STAFF_ROLES
from app.demo.guards import demo_protected, is_demo_journal
from app.models.journal_membership import JournalMembership, RoleEnum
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


# The same guidelines steer AI reviewers, so they are for the people who run
# or review for the journal, not for every signed-in user. Assigned reviewers
# also get them in the reviewer portal.
_GUIDELINE_ROLES = STAFF_ROLES | {RoleEnum.REVIEWER}


async def _guideline_reader(
    db: AsyncSession, user_id: uuid.UUID
) -> Callable[[uuid.UUID], bool]:
    """Which journals' review_guidelines this user may read."""
    rows = (
        await db.execute(
            select(JournalMembership.journal_id, JournalMembership.role).where(
                JournalMembership.user_id == user_id
            )
        )
    ).all()
    if any(j is None and r == RoleEnum.SUPER_ADMIN for j, r in rows):
        return lambda _journal_id: True
    allowed = {j for j, r in rows if j is not None and r in _GUIDELINE_ROLES}
    return allowed.__contains__


def _response(journal: Any, can_read: Callable[[uuid.UUID], bool]) -> JournalResponse:
    out = JournalResponse.model_validate(journal)
    if not can_read(out.id):
        out.review_guidelines = None
    return out


@router.get("", response_model=list[JournalResponse])
async def get_all_journals(
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
    service: JournalService = Depends(get_journal_service),
) -> list[JournalResponse]:
    """Get all journals; review_guidelines only where the user may read them."""
    can_read = await _guideline_reader(db, current_user.id)
    return [_response(j, can_read) for j in await service.get_all()]


@router.get("/mine", response_model=list[MyJournalResponse])
async def get_my_journals(
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> list[MyJournalResponse]:
    """Journals where the current user holds any role, with those roles."""
    can_read = await _guideline_reader(db, current_user.id)
    by_journal: dict[uuid.UUID, MyJournalResponse] = {}
    for m in await MembershipRepository(db).list_for_user(current_user.id):
        entry = by_journal.setdefault(
            m.journal_id,
            MyJournalResponse(journal=_response(m.journal, can_read), roles=[]),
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
    db: AsyncSession = Depends(get_db),
    service: JournalService = Depends(get_journal_service),
) -> JournalResponse:
    """Get a specific journal by ID."""
    journal = await service.get_by_id(journal_id)
    return _response(journal, await _guideline_reader(db, current_user.id))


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
