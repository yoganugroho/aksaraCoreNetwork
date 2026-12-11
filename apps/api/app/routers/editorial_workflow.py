"""
editorial-workflow routes (SPEC-editorial-workflow).

    GET    /manuscripts/{id}/editors                 staff who see it
    POST   /manuscripts/{id}/editors                 EIC, manager; first is lead (R2)
    POST   /manuscripts/{id}/editors/{user_id}/lead  EIC, manager
    DELETE /manuscripts/{id}/editors/{user_id}       EIC, manager; one stays
    GET    /manuscripts/{id}/desk                    handling editor, EIC (R3)
    POST   /manuscripts/{id}/desk/render             a template filled in, to edit
    POST   /manuscripts/{id}/desk/reject             desk reject, with the message
    POST   /manuscripts/{id}/desk/return             return to the author, with reasons
    POST   /manuscripts/{id}/desk/go-to-decision     revisions only (R1 ✚)
    GET    /manuscripts/{id}/timeline                staff or author view (R5)
    GET    /journals/{journal_id}/queue              staff; grouped, by editor, "mine"
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser, JournalAccess, require_journal_role
from app.core.permissions import STAFF_ROLES
from app.editorial_workflow import (
    assignments,
    desk,
    messages,
    queue,
    submission_check,
    timeline,
)
from app.editorial_workflow.messages import Kind
from app.routers import submissions as submissions_router
from app.schemas.editorial_workflow import (
    AssignEditorIn,
    DeskContext,
    DeskMessageOut,
    DeskRejectIn,
    EditorOut,
    QueueOut,
    ReasonOut,
    RenderIn,
    RenderOut,
    ReturnIn,
    StateOut,
    TemplateOut,
    TimelineOut,
)

router = APIRouter(tags=["editorial-workflow"])
Db = Annotated[AsyncSession, Depends(get_db)]
Staff = Annotated[JournalAccess, Depends(require_journal_role(*STAFF_ROLES))]


def _out(editors: list[assignments.Editor]) -> list[EditorOut]:
    return [EditorOut.model_validate(e) for e in editors]


@router.get("/manuscripts/{manuscript_id}/editors", response_model=list[EditorOut])
async def list_editors(
    manuscript_id: uuid.UUID, user: CurrentUser, db: Db
) -> list[EditorOut]:
    return _out(await assignments.list_editors(db, manuscript_id, user))


@router.post(
    "/manuscripts/{manuscript_id}/editors",
    response_model=list[EditorOut],
    status_code=status.HTTP_201_CREATED,
)
async def assign_editor(
    manuscript_id: uuid.UUID, body: AssignEditorIn, user: CurrentUser, db: Db
) -> list[EditorOut]:
    return _out(await assignments.assign(db, manuscript_id, user, body.user_id))


@router.post(
    "/manuscripts/{manuscript_id}/editors/{user_id}/lead",
    response_model=list[EditorOut],
)
async def set_lead(
    manuscript_id: uuid.UUID, user_id: uuid.UUID, user: CurrentUser, db: Db
) -> list[EditorOut]:
    return _out(await assignments.set_lead(db, manuscript_id, user, user_id))


@router.delete(
    "/manuscripts/{manuscript_id}/editors/{user_id}", response_model=list[EditorOut]
)
async def remove_editor(
    manuscript_id: uuid.UUID, user_id: uuid.UUID, user: CurrentUser, db: Db
) -> list[EditorOut]:
    return _out(await assignments.remove(db, manuscript_id, user, user_id))


# ── Desk review (R3, R4) ────────────────────────────────────────────────────


@router.get("/manuscripts/{manuscript_id}/desk", response_model=DeskContext)
async def desk_context(
    manuscript_id: uuid.UUID, user: CurrentUser, db: Db
) -> DeskContext:
    m, access = await desk.access(db, manuscript_id, user)
    # The staff view of the submission, exactly as the submissions page shows it.
    submission = await submissions_router.journal_submission(m.id, access, db)
    actions, sent = await desk.context(db, m)
    return DeskContext(
        submission=submission,
        editors=_out(await assignments.list_editors(db, m.id, user)),
        actions=actions,
        templates=[
            TemplateOut(id=t.id, kind=t.kind.value, label=t.label)
            for t in messages.TEMPLATES.values()
        ],
        reasons=[ReasonOut(id=k, label=v) for k, v in messages.REASONS.items()],
        messages=[DeskMessageOut.model_validate(x) for x in sent],
        submission_check=await submission_check.latest(db, m),
    )


@router.post("/manuscripts/{manuscript_id}/desk/render", response_model=RenderOut)
async def desk_render(
    manuscript_id: uuid.UUID, body: RenderIn, user: CurrentUser, db: Db
) -> RenderOut:
    text = await desk.render(db, manuscript_id, user, body.template_id, body.reasons)
    return RenderOut(text=text)


@router.post("/manuscripts/{manuscript_id}/desk/reject", response_model=DeskMessageOut)
async def desk_reject(
    manuscript_id: uuid.UUID, body: DeskRejectIn, user: CurrentUser, db: Db
) -> DeskMessageOut:
    sent = await desk.send(
        db, manuscript_id, user, Kind.DESK_REJECT, body.template_id, body.body, []
    )
    return DeskMessageOut.model_validate(sent)


@router.post("/manuscripts/{manuscript_id}/desk/return", response_model=DeskMessageOut)
async def desk_return(
    manuscript_id: uuid.UUID, body: ReturnIn, user: CurrentUser, db: Db
) -> DeskMessageOut:
    sent = await desk.send(
        db, manuscript_id, user, Kind.RETURN, body.template_id, body.body, body.reasons
    )
    return DeskMessageOut.model_validate(sent)


@router.post(
    "/manuscripts/{manuscript_id}/desk/go-to-decision", response_model=StateOut
)
async def desk_go_to_decision(
    manuscript_id: uuid.UUID, user: CurrentUser, db: Db
) -> StateOut:
    m = await desk.go_to_decision(db, manuscript_id, user)
    return StateOut(editorial_state=m.editorial_state)


# ── Timeline and queue (R5) ─────────────────────────────────────────────────


@router.get("/manuscripts/{manuscript_id}/timeline", response_model=TimelineOut)
async def manuscript_timeline(
    manuscript_id: uuid.UUID, user: CurrentUser, db: Db
) -> TimelineOut:
    role, items = await timeline.timeline(db, manuscript_id, user)
    return TimelineOut(view=role.value, items=items)


@router.get("/journals/{journal_id}/queue", response_model=QueueOut)
async def journal_queue(
    access: Staff,
    db: Db,
    editor_id: uuid.UUID | None = None,
    mine: bool | None = None,
) -> QueueOut:
    """`mine` (the default for associate editors) is `editor_id` = the caller."""
    if mine if mine is not None else queue.mine_by_default(access):
        editor_id = access.user.id
    return QueueOut(**await queue.queue(db, access, editor_id))
