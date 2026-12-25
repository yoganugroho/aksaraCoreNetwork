"""
The production view and the manager's queue (SPEC-production R5; task T5).

`progress` works out, from the rounds, galleys and proofs, whose turn it is
(`editor`, `author`, or `publishing` once the current galley is signed off)
and since when. The view adds what the caller may do now. Staff see every
note; authors don't see the editor's reason for skipping copyedit or for
signing off without them. Reviewers, and anyone else, get 404.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import JournalAccess
from app.core.errors import problem
from app.editorial_workflow.actions import author_roles, staff_roles, visible
from app.editorial_workflow.state import is_author
from app.models.file import File, FileStage
from app.models.manuscript import EditorialState as State
from app.models.manuscript import Manuscript
from app.models.production import CopyeditRound, CopyeditSkip, Proof
from app.models.user import User
from app.production.catalog import (
    ANSWERS_FOR_THE_AUTHOR,
    RUNS_PRODUCTION,
    SIGN_OFF_WITHOUT_AUTHOR_AFTER,
)
from app.submissions import views as submission_views

IN_PRODUCTION_STATES = (State.ACCEPTED, State.IN_COPYEDIT, State.IN_PRODUCTION)


@dataclass
class Progress:
    rounds: list[CopyeditRound]
    galleys: list[File]  # oldest first; the last is current
    proofs: list[Proof]
    skip: CopyeditSkip | None
    turn: str | None
    since: datetime | None

    @property
    def open_round(self) -> CopyeditRound | None:
        return next((r for r in self.rounds if r.status == "OPEN"), None)

    @property
    def unfinished_proof(self) -> Proof | None:
        return next(
            (p for p in self.proofs if p.status in ("REQUESTED", "AUTHOR_APPROVED")),
            None,
        )

    @property
    def current_galley(self) -> File | None:
        return self.galleys[-1] if self.galleys else None

    def signed_off(self, galley: File) -> bool:
        return any(
            p.galley_file_id == galley.id and p.status == "SIGNED_OFF"
            for p in self.proofs
        )


async def progress(db: AsyncSession, m: Manuscript) -> Progress:
    return (await progress_of(db, [m]))[m.id]


async def progress_of(
    db: AsyncSession, manuscripts: Sequence[Manuscript]
) -> dict[uuid.UUID, Progress]:
    """Each manuscript's progress by id, in a fixed number of queries."""
    ids = [m.id for m in manuscripts]
    out = {i: Progress([], [], [], None, None, None) for i in ids}
    for rnd in await db.scalars(
        select(CopyeditRound)
        .where(CopyeditRound.manuscript_id.in_(ids))
        .order_by(CopyeditRound.number)
    ):
        out[rnd.manuscript_id].rounds.append(rnd)
    for galley in await db.scalars(
        select(File)
        .where(File.manuscript_id.in_(ids), File.stage == FileStage.GALLEY)
        .order_by(File.created_at, File.id)
    ):
        out[galley.manuscript_id].galleys.append(galley)
    for proof in await db.scalars(
        select(Proof)
        .where(Proof.manuscript_id.in_(ids))
        .order_by(Proof.requested_at, Proof.id)
    ):
        out[proof.manuscript_id].proofs.append(proof)
    for skip in await db.scalars(
        select(CopyeditSkip).where(CopyeditSkip.manuscript_id.in_(ids))
    ):
        out[skip.manuscript_id].skip = skip
    for m in manuscripts:
        p = out[m.id]
        p.turn, p.since = _turn(m, p)
    return out


def _latest(*moments: datetime | None) -> datetime | None:
    found = [t for t in moments if t is not None]
    return max(found) if found else None


def _turn(m: Manuscript, p: Progress) -> tuple[str | None, datetime | None]:
    state = State(m.editorial_state)
    if state == State.ACCEPTED:
        return "editor", m.updated_at
    if state == State.IN_COPYEDIT:
        if (rnd := p.open_round) is not None:
            return "author", rnd.sent_at
        return "editor", _latest(*(r.answered_at for r in p.rounds))
    if state != State.IN_PRODUCTION:
        return None, None
    if (proof := p.unfinished_proof) is not None:
        if proof.status == "REQUESTED":
            return "author", proof.requested_at
        return "editor", proof.author_answered_at
    galley = p.current_galley
    if galley is not None and p.signed_off(galley):
        return "publishing", _latest(*(x.signed_off_at for x in p.proofs))
    since = _latest(
        galley.created_at if galley else None,
        *(x.author_answered_at for x in p.proofs),
        *(r.answered_at for r in p.rounds),
        p.skip.skipped_at if p.skip else None,
    )
    return "editor", since or m.updated_at


def _staff_actions(m: Manuscript, p: Progress, now: datetime) -> list[str]:
    state = State(m.editorial_state)
    if state == State.ACCEPTED:
        return ["send_copyedit", "skip_copyedit"]
    if state == State.IN_COPYEDIT:
        return [] if p.open_round else ["send_copyedit"]
    if state != State.IN_PRODUCTION:
        return []
    if (proof := p.unfinished_proof) is not None:
        overdue = now - proof.requested_at >= SIGN_OFF_WITHOUT_AUTHOR_AFTER
        if proof.status == "AUTHOR_APPROVED" or overdue:
            return ["sign_off"]
        return []
    galley = p.current_galley
    actions = ["upload_galley"]
    if galley is not None and not p.signed_off(galley):
        actions.append("request_proof")
    return sorted(actions)


def _author_actions(p: Progress) -> list[str]:
    actions = []
    if p.open_round is not None:
        actions += ["approve_copyedit", "request_changes"]
    proof = p.unfinished_proof
    if proof is not None and proof.status == "REQUESTED":
        actions += ["approve_proof", "send_corrections"]
    return actions


async def view(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> dict[str, Any]:
    try:
        m, roles = await visible(db, manuscript_id, user)
        staff = True
    except HTTPException:
        m = await db.get(Manuscript, manuscript_id)
        if m is None or m.journal_id is None or not await is_author(db, m, user.id):
            raise problem(404, "not-found", "Not Found", "No such manuscript") from None
        staff, roles = False, frozenset()

    p = await progress(db, m)
    now = datetime.now(UTC)
    actions: list[str] = []
    if staff and await staff_roles(db, m, user, roles) & RUNS_PRODUCTION:
        actions = _staff_actions(m, p, now)
    elif not staff and await author_roles(db, m, user) & ANSWERS_FOR_THE_AUTHOR:
        actions = _author_actions(p)

    current = p.current_galley
    return {
        "editorial_state": m.editorial_state,
        "turn": p.turn,
        "since": p.since,
        "skip": None
        if p.skip is None
        else {
            "skipped_at": p.skip.skipped_at,
            "note": p.skip.note if staff else None,
        },
        "rounds": p.rounds,
        "galleys": [
            {
                "file_id": g.id,
                "original_filename": g.original_filename,
                "uploaded_at": g.created_at,
                "current": g is current,
                "signed_off": p.signed_off(g),
            }
            for g in p.galleys
        ],
        "proofs": [
            {
                **{c: getattr(x, c) for c in _PROOF_FIELDS},
                "override_reason": x.override_reason if staff else None,
            }
            for x in p.proofs
        ],
        "actions": actions,
    }


_PROOF_FIELDS = (
    "id",
    "galley_file_id",
    "status",
    "requested_at",
    "author_answered_at",
    "author_note",
    "author_file_id",
    "signed_off_at",
)


async def queue(db: AsyncSession, access: JournalAccess) -> list[dict[str, Any]]:
    """Every accepted manuscript not yet scheduled, the staff member may see,
    longest waiting first."""
    found = await db.scalars(
        select(Manuscript).where(
            submission_views.staff_scope(access),
            Manuscript.editorial_state.in_([s.value for s in IN_PRODUCTION_STATES]),
        )
    )
    progress_by_id = await progress_of(db, found.all())
    out = []
    for row in await submission_views.rows_for(db, list(progress_by_id)):
        p = progress_by_id[row["id"]]
        out.append({**row, "turn": p.turn, "since": p.since})
    return sorted(out, key=lambda r: r["since"] or r["updated_at"])
