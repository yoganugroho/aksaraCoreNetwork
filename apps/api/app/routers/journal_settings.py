"""Journal settings (SPEC-journal-setup R6): staff read, the manager changes."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import JournalAccess, require_journal_role
from app.core.permissions import STAFF_ROLES
from app.demo.guards import demo_protected, is_demo_journal
from app.journal_setup.service import update_settings
from app.models.journal_membership import RoleEnum
from app.schemas.journal_settings import JournalSettings, JournalSettingsUpdate

router = APIRouter(prefix="/journals", tags=["journal-setup"])

Staff = Annotated[JournalAccess, Depends(require_journal_role(*STAFF_ROLES))]
Manager = Annotated[
    JournalAccess, Depends(require_journal_role(RoleEnum.JOURNAL_MANAGER))
]


@router.get("/{journal_id}/settings", response_model=JournalSettings)
async def get_settings(access: Staff) -> JournalSettings:
    return JournalSettings.model_validate(access.journal)


@router.patch("/{journal_id}/settings", response_model=JournalSettings)
async def patch_settings(
    body: JournalSettingsUpdate,
    access: Manager,
    db: AsyncSession = Depends(get_db),
) -> JournalSettings:
    changes = body.model_dump(exclude_unset=True)
    if is_demo_journal(access.journal.id) and any(
        key in changes and changes[key] != getattr(access.journal, key)
        for key in ("short_name", "custom_domain")
    ):
        # Either would move the sample journal away from /j/jos.
        raise demo_protected(
            "The sample journal's short name and domain can't change in the demo."
        )
    journal = await update_settings(
        db, access.journal, changes, actor_id=access.user.id
    )
    return JournalSettings.model_validate(journal)
