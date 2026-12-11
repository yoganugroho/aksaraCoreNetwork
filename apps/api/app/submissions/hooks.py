"""
What `submissions` plugs into other modules, registered on import (from
app.events, so the API and the worker both have them):

- files: a contributor linked to an account gets the author view of the
  manuscript (SPEC-submissions R4), before the staff check, so staff who are
  authors get the author view (domain-model path 9).
- ai-gateway: rule 6, `no-author-consent`, reads the consent given at the
  Start step (SPEC-submissions R6).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.ai_gateway.policy import register_author_consent
from app.files.access import ViewerRole, register_viewer_role
from app.models.contributor import Contributor
from app.models.manuscript import Manuscript
from app.models.user import User


async def _linked_contributor(
    db: AsyncSession, user: User, m: Manuscript
) -> ViewerRole | None:
    found = await db.execute(
        select(Contributor.id)
        .where(Contributor.manuscript_id == m.id, Contributor.user_id == user.id)
        .limit(1)
    )
    return ViewerRole.AUTHOR if found.first() else None


def _consented(db: Session, manuscript_id: uuid.UUID) -> bool:
    at = db.execute(
        select(Manuscript.ai_consent_at).where(Manuscript.id == manuscript_id)
    ).scalar_one_or_none()
    return at is not None


register_viewer_role(_linked_contributor, before_staff=True)
register_author_consent(_consented)
