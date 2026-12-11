"""
Desk review (SPEC-editorial-workflow R3, R4; task W3).

The handling editor or an EIC reviews a manuscript in `DESK_REVIEW` and
either rejects it at the desk, returns it to the author for fixes (a new
version opens, so the submitted one stays frozen, decision 1), sends it to
review (peer-review), or, for a revision only, goes straight to a decision.
Reject and return each send the author a message: a template from
messages.py, edited by the editor, stored and emailed as sent.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import JournalAccess
from app.editorial_workflow import messages
from app.editorial_workflow.assignments import visible
from app.editorial_workflow.messages import Kind
from app.editorial_workflow.state import is_handling_editor, transition
from app.events import Actor
from app.models.desk_message import DeskMessage
from app.models.journal import Journal
from app.models.journal_membership import RoleEnum
from app.models.manuscript import EditorialState, Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.user import User
from app.notifications.types import NotificationType
from app.services.notification_service import notify
from app.submissions import revision, views
from app.submissions.service import problem

BODY_MAX = 20_000

_TO = {
    Kind.DESK_REJECT: EditorialState.DESK_REJECTED,
    Kind.RETURN: EditorialState.RETURNED_TO_AUTHOR,
}
_NOTICE = {
    Kind.DESK_REJECT: NotificationType.EDITORIAL_WORKFLOW_DESK_REJECTED,
    Kind.RETURN: NotificationType.EDITORIAL_WORKFLOW_RETURNED,
}


async def access(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, *, lock: bool = False
) -> tuple[Manuscript, JournalAccess]:
    """The handling editor or an EIC of the journal (R3); 404 for staff who
    don't see the manuscript, 403 for staff who see it but don't handle it."""
    m, roles = await visible(db, manuscript_id, user, lock=lock)
    if RoleEnum.EDITOR_IN_CHIEF not in roles and not await is_handling_editor(
        db, m, user.id
    ):
        raise problem(
            403,
            "forbidden",
            "Forbidden",
            "Only the handling editor or an editor-in-chief does desk review",
        )
    journal = await db.get(Journal, m.journal_id)
    return m, JournalAccess(user, journal, roles, is_platform_admin=False)


async def _latest_submitted(db: AsyncSession, m: Manuscript) -> ManuscriptVersion:
    found = await db.execute(
        select(ManuscriptVersion)
        .where(
            ManuscriptVersion.manuscript_id == m.id,
            ManuscriptVersion.submitted_at.is_not(None),
        )
        .order_by(ManuscriptVersion.number.desc())
        .limit(1)
    )
    return found.scalar_one()


def allowed_actions(m: Manuscript, version_number: int) -> list[str]:
    """What R1 allows the desk from the current state."""
    if m.editorial_state != EditorialState.DESK_REVIEW.value:
        return []
    actions = ["desk_reject", "return", "send_to_review"]
    if version_number > 1:  # R1 ✚: revisions only
        actions.append("go_to_decision")
    return actions


async def context(
    db: AsyncSession, m: Manuscript
) -> tuple[list[str], list[DeskMessage]]:
    """The actions allowed now and the messages sent so far, oldest first."""
    version = await _latest_submitted(db, m)
    found = await db.execute(
        select(DeskMessage)
        .where(DeskMessage.manuscript_id == m.id)
        .order_by(DeskMessage.sent_at, DeskMessage.id)
    )
    return allowed_actions(m, version.number), list(found.scalars())


def _corresponding(snapshot: dict[str, Any]) -> dict[str, Any] | None:
    return next(
        (c for c in snapshot["contributors"] if c.get("is_corresponding")), None
    )


async def _placeholders(
    db: AsyncSession, m: Manuscript, version: ManuscriptVersion, editor: User
) -> dict[str, Any]:
    [row] = await views.rows_for(db, [m.id])
    corresponding = _corresponding(version.snapshot or {"contributors": []})
    submitter = await db.get(User, m.owner_id)
    return {
        "author_name": corresponding["display_name"]
        if corresponding
        else submitter.full_name,
        "title": row["title"] or "",
        "number": row["display_number"],
        "journal_name": row["journal_name"],
        "editor_name": editor.full_name,
    }


def _template(template_id: str, kind: Kind | None = None) -> messages.Template:
    t = messages.TEMPLATES.get(template_id)
    if t is None or (kind is not None and t.kind != kind):
        raise problem(
            422,
            "validation",
            "Invalid Message",
            "Some fields are not valid",
            {"template_id": "Pick one of the listed templates"},
        )
    return t


def _reasons(kind: Kind, reasons: list[str]) -> list[str]:
    unknown = [r for r in reasons if r not in messages.REASONS]
    if unknown or (kind == Kind.DESK_REJECT and reasons):
        error = "Pick reasons from the list" if unknown else "Only a return has reasons"
    elif kind == Kind.RETURN and not reasons:
        error = "Pick at least one reason"
    else:
        return list(dict.fromkeys(reasons))
    raise problem(
        422,
        "validation",
        "Invalid Message",
        "Some fields are not valid",
        {"reasons": error},
    )


async def render(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    user: User,
    template_id: str,
    reasons: list[str],
) -> str:
    """The template filled in for this manuscript, for the editor to edit."""
    m, _ = await access(db, manuscript_id, user)
    t = _template(template_id)
    reasons = _reasons(t.kind, reasons)
    version = await _latest_submitted(db, m)
    fields = await _placeholders(db, m, version, user)
    return messages.render(
        t.id, {**fields, "reasons": [messages.REASONS[r] for r in reasons]}
    )


async def _recipients(
    db: AsyncSession, m: Manuscript, version: ManuscriptVersion
) -> list[User | str]:
    """The submitter and the corresponding author, once each."""
    out: dict[str, User | str] = {}
    submitter = await db.get(User, m.owner_id)
    out[submitter.email.lower()] = submitter
    c = _corresponding(version.snapshot or {"contributors": []})
    if c is not None:
        linked = c.get("user_id") and await db.get(User, uuid.UUID(c["user_id"]))
        if linked:
            out.setdefault(linked.email.lower(), linked)
        elif c.get("email"):
            out.setdefault(c["email"].lower(), c["email"])
    return list(out.values())


async def send(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    user: User,
    kind: Kind,
    template_id: str,
    body: str,
    reasons: list[str],
) -> DeskMessage:
    """Desk reject or return to the author, in one transaction."""
    m, _ = await access(db, manuscript_id, user, lock=True)
    _template(template_id, kind)
    reasons = _reasons(kind, reasons)
    body = body.strip()
    if not body or len(body) > BODY_MAX:
        raise problem(
            422,
            "validation",
            "Invalid Message",
            "Some fields are not valid",
            {"body": f"Write a message of at most {BODY_MAX} characters"},
        )
    version = await _latest_submitted(db, m)
    fields = await _placeholders(db, m, version, user)  # before the state moves

    await transition(db, m, _TO[kind], Actor.user(user.id), {})
    message = DeskMessage(
        manuscript_id=m.id,
        version_id=version.id,
        kind=kind.value,
        template_id=template_id,
        reasons=reasons,
        body=body,
        sent_by_id=user.id,
    )
    db.add(message)
    if kind == Kind.RETURN:
        await revision.open_revision(db, m, Actor.user(user.id))
    for recipient in await _recipients(db, m, version):
        await notify(
            db,
            type=_NOTICE[kind],
            recipient=recipient,
            context={
                "name": recipient.full_name
                if isinstance(recipient, User)
                else fields["author_name"],
                "title": fields["title"],
                "journal_name": fields["journal_name"],
                "number": fields["number"],
                "body": body,
            },
            journal_id=m.journal_id,
            link_path="/dashboard/submissions",
        )
    m.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(message)
    return message


async def go_to_decision(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> Manuscript:
    """R1 ✚: a revision may skip review and go straight to a decision."""
    m, _ = await access(db, manuscript_id, user, lock=True)
    version = await _latest_submitted(db, m)
    if version.number == 1:
        raise problem(
            409,
            "invalid-transition",
            "Invalid Transition",
            "Only a revision can go straight to a decision",
        )
    await transition(db, m, EditorialState.AWAITING_DECISION, Actor.user(user.id), {})
    m.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(m)
    return m
