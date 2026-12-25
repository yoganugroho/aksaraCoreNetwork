"""
Revisions and withdrawal (SPEC-submissions R8, task S7).

- `open_revision(db, manuscript, actor)`: called by `decisions` (M1-11) when a
  revision is requested. Adds version n+1 as a draft. Texts, contributors and
  declarations live on the manuscript, so the new draft starts from what was
  last submitted; files start empty, and the response to reviewers is cleared
  for the new round. The state move is the caller's.
- `put_response_to_reviewers`: the text form of the response (the PDF form is
  a draft file with component RESPONSE_TO_REVIEWERS).
- `withdraw`: the submitter, with a reason, from any state that isn't final.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import problem
from app.editorial_workflow.transitions import BEFORE_ACCEPTANCE
from app.events import Actor, emit
from app.files.service import FileService
from app.models.manuscript import EditorialState, Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.user import User
from app.submissions import coauthors, service
from app.submissions.catalog import RESPONSE_TO_REVIEWERS_MAX
from app.submissions.events import VERSION_OPENED
from app.submissions.state import transition


async def open_revision(
    db: AsyncSession, m: Manuscript, actor: Actor
) -> ManuscriptVersion:
    """Version n+1 as a draft. The caller commits, with its own state move."""
    current = await service.current_version(db, m)
    if current.submitted_at is None:
        raise problem(
            409,
            "revision-open",
            "Revision Already Open",
            "The current version hasn't been submitted yet",
        )
    version = await FileService(db).create_version(m, current.number + 1)
    m.response_to_reviewers = None
    emit(
        db,
        VERSION_OPENED,
        actor=actor,
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"version_id": version.id, "number": version.number},
    )
    return version


async def put_response_to_reviewers(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, text: str | None
) -> str | None:
    m, version, _ = await service.editable(db, manuscript_id, user)
    if version.number == 1:
        raise problem(
            422,
            "validation",
            "Invalid Submission",
            "A response to reviewers belongs to a revision",
            {"response_to_reviewers": "A response to reviewers belongs to a revision"},
        )
    text = (text or "").strip() or None
    if text and len(text) > RESPONSE_TO_REVIEWERS_MAX:
        raise problem(
            422,
            "validation",
            "Invalid Submission",
            "Some fields are not valid",
            {
                "response_to_reviewers": (
                    f"Keep the response to {RESPONSE_TO_REVIEWERS_MAX} characters"
                )
            },
        )
    m.response_to_reviewers = text
    m.updated_at = datetime.now(UTC)
    await db.commit()
    return text


async def withdraw(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, reason: str
) -> Manuscript:
    m = await service.own_manuscript(db, manuscript_id, user, lock=True)
    reason = reason.strip()
    if not reason:
        raise problem(
            422,
            "validation",
            "Invalid Submission",
            "Some fields are not valid",
            {"reason": "Say why you are withdrawing"},
        )
    if EditorialState(m.editorial_state) not in BEFORE_ACCEPTANCE:
        raise problem(
            409,
            "invalid-transition",
            "Invalid Transition",
            "This manuscript can no longer be withdrawn",
        )
    now = datetime.now(UTC)
    await coauthors.end_wait(db, m)  # no co-author link outlives the manuscript
    await transition(db, m, EditorialState.WITHDRAWN, Actor.user(user.id), {})
    m.withdrawn_at, m.withdrawal_reason = now, reason
    m.updated_at = now
    await db.commit()
    await db.refresh(m)
    return m
