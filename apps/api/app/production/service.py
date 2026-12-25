"""
Starting production, copyedit rounds, the galley and its proof
(SPEC-production R1-R4; tasks T3, T4).

The handling editor or EIC (catalog.RUNS_PRODUCTION) skips copyedit or sends
round n with a COPYEDIT file; the submitter or corresponding author approves
it or asks for changes. Every state change goes through
`editorial_workflow.state.transition`, which checks the same roles again;
this module emits the events, since its workflow rows don't. All files are
stored on the accepted version: the manuscript's latest.

The current galley is the newest GALLEY file; it is ready for `publishing`
once a proof of it is signed off (`production.proof.signed_off`). No new
galley is taken while a proof waits for the author or the editor, and the
author's marked-up file is stored as COPYEDIT, so it is never a galley.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime

import fitz
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import problem
from app.editorial_workflow.actions import ManuscriptAction, act_on
from app.editorial_workflow.state import transition
from app.events import Actor, emit
from app.files.pdf_anonymize import PdfAnonymizeError, strip_active_content
from app.files.service import FileService, check_upload
from app.models.file import File, FileStage
from app.models.manuscript import EditorialState, Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.production import CopyeditRound, CopyeditSkip, Proof
from app.models.user import User
from app.notifications.types import NotificationType
from app.production import events
from app.production.catalog import (
    ANSWERS_FOR_THE_AUTHOR,
    RUNS_PRODUCTION,
    SIGN_OFF_WITHOUT_AUTHOR_AFTER,
)
from app.production.notices import tell_authors, tell_editors


def _invalid(field: str, message: str) -> HTTPException:
    return problem(422, "validation", "Invalid Request", message, {field: message})


def _note(note: str | None, *, required: bool) -> str | None:
    note = (note or "").strip()
    if required and not note:
        raise _invalid("note", "Write a note")
    return note or None


def _wrong_state(m: Manuscript) -> HTTPException:
    return problem(
        409,
        "invalid-transition",
        "Invalid Transition",
        f"A manuscript in {m.editorial_state} has no copyedit step to take",
    )


# ── Who ───────────────────────────────────────────────────────────────────


_RUN = ManuscriptAction(
    RUNS_PRODUCTION, "Only the handling editor or editor-in-chief runs production"
)
_IN_PRODUCTION = replace(
    _RUN,
    states=frozenset({EditorialState.IN_PRODUCTION}),
    wrong_state="A manuscript in {state} is not in production",
)
_ANSWER = ManuscriptAction(
    ANSWERS_FOR_THE_AUTHOR, "Only the submitter or the corresponding author answers"
)


async def _accepted_version(db: AsyncSession, m: Manuscript) -> ManuscriptVersion:
    return await db.scalar(
        select(ManuscriptVersion)
        .where(ManuscriptVersion.manuscript_id == m.id)
        .order_by(ManuscriptVersion.number.desc())
        .limit(1)
    )


# ── Skip (R1) ─────────────────────────────────────────────────────────────


async def skip_copyedit(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, note: str | None
) -> Manuscript:
    m, _ = await act_on(db, manuscript_id, user, _RUN)
    text = _note(note, required=True)
    actor = Actor.user(user.id)
    await transition(db, m, EditorialState.IN_PRODUCTION, actor, {})
    db.add(CopyeditSkip(manuscript_id=m.id, note=text, skipped_by=user.id))
    emit(
        db,
        events.COPYEDIT_SKIPPED,
        actor=actor,
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={},
    )
    await db.commit()
    await db.refresh(m)
    return m


# ── Rounds (R2) ───────────────────────────────────────────────────────────


async def _open_round(db: AsyncSession, m: Manuscript) -> CopyeditRound | None:
    return await db.scalar(
        select(CopyeditRound).where(
            CopyeditRound.manuscript_id == m.id, CopyeditRound.status == "OPEN"
        )
    )


async def send_round(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    user: User,
    *,
    note: str | None,
    data: bytes,
    filename: str,
) -> CopyeditRound:
    m, _ = await act_on(db, manuscript_id, user, _RUN)
    text = _note(note, required=True)
    state = EditorialState(m.editorial_state)
    if state == EditorialState.IN_COPYEDIT:
        if await _open_round(db, m) is not None:
            raise problem(
                409,
                "round-open",
                "Round Open",
                "The author hasn't answered the current copyedit round yet",
            )
    elif state != EditorialState.ACCEPTED:
        raise _wrong_state(m)

    version = await _accepted_version(db, m)
    f = await FileService(db).add_file(
        manuscript=m,
        version=version,
        stage=FileStage.COPYEDIT,
        data=data,
        original_filename=filename,
        uploaded_by=user.id,
    )
    actor = Actor.user(user.id)
    if state == EditorialState.ACCEPTED:
        await transition(db, m, EditorialState.IN_COPYEDIT, actor, {})
    last = await db.scalar(
        select(func.max(CopyeditRound.number)).where(
            CopyeditRound.manuscript_id == m.id
        )
    )
    rnd = CopyeditRound(
        manuscript_id=m.id,
        version_id=version.id,
        number=(last or 0) + 1,
        editor_file_id=f.id,
        editor_note=text,
        sent_by=user.id,
    )
    db.add(rnd)
    await db.flush()
    emit(
        db,
        events.COPYEDIT_SENT,
        actor=actor,
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"round_id": rnd.id},
    )
    await tell_authors(db, m, NotificationType.PRODUCTION_COPYEDIT_SENT)
    await db.commit()
    await db.refresh(rnd)
    return rnd


async def _round(db: AsyncSession, m: Manuscript, number: int) -> CopyeditRound:
    rnd = await db.scalar(
        select(CopyeditRound)
        .where(CopyeditRound.manuscript_id == m.id, CopyeditRound.number == number)
        .with_for_update()
    )
    if rnd is None:
        raise problem(404, "not-found", "Not Found", "No such copyedit round")
    if rnd.status != "OPEN":
        raise problem(
            409, "round-answered", "Round Answered", "This round has been answered"
        )
    return rnd


async def approve(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    number: int,
    user: User,
    note: str | None,
) -> CopyeditRound:
    m, _ = await act_on(db, manuscript_id, user, _ANSWER)
    rnd = await _round(db, m, number)
    rnd.status = "APPROVED"
    rnd.answered_by, rnd.answered_at = user.id, datetime.now(UTC)
    rnd.answer_note = _note(note, required=False)
    actor = Actor.user(user.id)
    await transition(db, m, EditorialState.IN_PRODUCTION, actor, {})
    emit(
        db,
        events.COPYEDIT_APPROVED,
        actor=actor,
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"round_id": rnd.id},
    )
    await tell_editors(
        db,
        m,
        NotificationType.PRODUCTION_COPYEDIT_ANSWERED,
        also=rnd.sent_by,
        answer="approved the copyedited file",
    )
    await db.commit()
    await db.refresh(rnd)
    return rnd


async def request_changes(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    number: int,
    user: User,
    *,
    note: str | None,
    data: bytes | None,
    filename: str | None,
) -> CopyeditRound:
    m, _ = await act_on(db, manuscript_id, user, _ANSWER)
    text = _note(note, required=True)
    rnd = await _round(db, m, number)
    own: File | None = None
    if data:
        own = await FileService(db).add_file(
            manuscript=m,
            version=await db.get(ManuscriptVersion, rnd.version_id),
            stage=FileStage.COPYEDIT,
            data=data,
            original_filename=filename or "corrections.pdf",
            uploaded_by=user.id,
        )
    rnd.status = "CHANGES_REQUESTED"
    rnd.answered_by, rnd.answered_at = user.id, datetime.now(UTC)
    rnd.answer_note = text
    rnd.author_file_id = own.id if own else None
    emit(
        db,
        events.COPYEDIT_CHANGES_REQUESTED,
        actor=Actor.user(user.id),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"round_id": rnd.id},
    )
    await tell_editors(
        db,
        m,
        NotificationType.PRODUCTION_COPYEDIT_ANSWERED,
        also=rnd.sent_by,
        answer="asked for changes",
    )
    await db.commit()
    await db.refresh(rnd)
    return rnd


# ── Galley (R3) ───────────────────────────────────────────────────────────


async def _unfinished_proof(db: AsyncSession, m: Manuscript) -> Proof | None:
    return await db.scalar(
        select(Proof).where(
            Proof.manuscript_id == m.id,
            Proof.status.in_(("REQUESTED", "AUTHOR_APPROVED")),
        )
    )


async def current_galley(db: AsyncSession, m: Manuscript) -> File | None:
    return await db.scalar(
        select(File)
        .where(File.manuscript_id == m.id, File.stage == FileStage.GALLEY)
        .order_by(File.created_at.desc(), File.id.desc())
        .limit(1)
    )


def _has_text(data: bytes) -> bool:
    doc = fitz.open(stream=data, filetype="pdf")
    try:
        return any(page.get_text().strip() for page in doc)
    finally:
        doc.close()


async def upload_galley(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    user: User,
    *,
    data: bytes,
    filename: str,
) -> tuple[File, list[str]]:
    """A PDF galley without active content, and warnings ("no-text-layer")."""
    m, _ = await act_on(db, manuscript_id, user, _IN_PRODUCTION)
    if await _unfinished_proof(db, m) is not None:
        raise problem(
            409,
            "proof-open",
            "Proof Open",
            "A proof of the current galley is waiting for an answer",
        )
    check_upload(FileStage.GALLEY, data)  # 413/415 before any work
    try:
        clean = strip_active_content(data)
    except PdfAnonymizeError as exc:
        raise _invalid("file", str(exc)) from exc
    f = await FileService(db).add_file(
        manuscript=m,
        version=await _accepted_version(db, m),
        stage=FileStage.GALLEY,
        data=clean,
        original_filename=filename,
        uploaded_by=user.id,
    )
    emit(
        db,
        events.GALLEY_UPLOADED,
        actor=Actor.user(user.id),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"file_id": f.id},
    )
    await db.commit()
    await db.refresh(f)
    return f, [] if _has_text(clean) else ["no-text-layer"]


# ── Proof (R4) ────────────────────────────────────────────────────────────


async def request_proof(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> Proof:
    m, _ = await act_on(db, manuscript_id, user, _IN_PRODUCTION)
    galley = await current_galley(db, m)
    if galley is None:
        raise problem(409, "no-galley", "No Galley", "Upload a galley first")
    if await _unfinished_proof(db, m) is not None:
        raise problem(
            409, "proof-open", "Proof Open", "A proof is already waiting for an answer"
        )
    signed = await db.scalar(
        select(Proof.id).where(
            Proof.galley_file_id == galley.id, Proof.status == "SIGNED_OFF"
        )
    )
    if signed is not None:
        raise problem(
            409,
            "already-signed-off",
            "Already Signed Off",
            "This galley is signed off; upload a new one to proof again",
        )
    proof = Proof(manuscript_id=m.id, galley_file_id=galley.id, requested_by=user.id)
    db.add(proof)
    await db.flush()
    emit(
        db,
        events.PROOF_REQUESTED,
        actor=Actor.user(user.id),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"proof_id": proof.id},
    )
    await tell_authors(db, m, NotificationType.PRODUCTION_PROOF_REQUESTED)
    await db.commit()
    await db.refresh(proof)
    return proof


async def _proof(
    db: AsyncSession, m: Manuscript, proof_id: uuid.UUID, *, waiting_for: str
) -> Proof:
    proof = await db.scalar(
        select(Proof)
        .where(Proof.id == proof_id, Proof.manuscript_id == m.id)
        .with_for_update()
    )
    if proof is None:
        raise problem(404, "not-found", "Not Found", "No such proof")
    if proof.status not in waiting_for.split():
        raise problem(
            409, "proof-answered", "Proof Answered", f"This proof is {proof.status}"
        )
    return proof


async def approve_proof(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    proof_id: uuid.UUID,
    user: User,
    note: str | None,
) -> Proof:
    m, _ = await act_on(db, manuscript_id, user, _ANSWER)
    proof = await _proof(db, m, proof_id, waiting_for="REQUESTED")
    proof.status = "AUTHOR_APPROVED"
    proof.author_answered_by, proof.author_answered_at = user.id, datetime.now(UTC)
    proof.author_note = _note(note, required=False)
    emit(
        db,
        events.PROOF_APPROVED,
        actor=Actor.user(user.id),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"proof_id": proof.id},
    )
    await tell_editors(
        db,
        m,
        NotificationType.PRODUCTION_PROOF_ANSWERED,
        also=proof.requested_by,
        answer="approved the proof",
    )
    await db.commit()
    await db.refresh(proof)
    return proof


async def send_corrections(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    proof_id: uuid.UUID,
    user: User,
    *,
    note: str | None,
    data: bytes | None,
    filename: str | None,
) -> Proof:
    m, _ = await act_on(db, manuscript_id, user, _ANSWER)
    text = _note(note, required=True)
    proof = await _proof(db, m, proof_id, waiting_for="REQUESTED")
    own: File | None = None
    if data:
        own = await FileService(db).add_file(
            manuscript=m,
            version=await _accepted_version(db, m),
            stage=FileStage.COPYEDIT,
            data=data,
            original_filename=filename or "corrections.pdf",
            uploaded_by=user.id,
        )
    proof.status = "CORRECTIONS_SENT"
    proof.author_answered_by, proof.author_answered_at = user.id, datetime.now(UTC)
    proof.author_note = text
    proof.author_file_id = own.id if own else None
    emit(
        db,
        events.PROOF_CORRECTIONS_SENT,
        actor=Actor.user(user.id),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"proof_id": proof.id},
    )
    await tell_editors(
        db,
        m,
        NotificationType.PRODUCTION_PROOF_ANSWERED,
        also=proof.requested_by,
        answer="sent corrections to the proof",
    )
    await db.commit()
    await db.refresh(proof)
    return proof


async def sign_off(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    proof_id: uuid.UUID,
    user: User,
    reason: str | None,
) -> Proof:
    """After the author approved, or after the timeout with a reason
    (decision 2). The galley is then ready for `publishing`."""
    m, _ = await act_on(db, manuscript_id, user, _IN_PRODUCTION)
    proof = await _proof(db, m, proof_id, waiting_for="REQUESTED AUTHOR_APPROVED")
    now = datetime.now(UTC)
    override = None
    if proof.status == "REQUESTED":
        if now - proof.requested_at < SIGN_OFF_WITHOUT_AUTHOR_AFTER:
            days = SIGN_OFF_WITHOUT_AUTHOR_AFTER.days
            raise problem(
                409,
                "author-not-answered",
                "Author Not Answered",
                f"Wait for the author, or {days} days from the request",
            )
        override = (reason or "").strip()
        if not override:
            raise _invalid("reason", "Say why you sign off without the author")
    proof.status = "SIGNED_OFF"
    proof.signed_off_by, proof.signed_off_at = user.id, now
    proof.override_reason = override
    emit(
        db,
        events.PROOF_SIGNED_OFF,
        actor=Actor.user(user.id),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"proof_id": proof.id, "file_id": proof.galley_file_id},
    )
    await db.commit()
    await db.refresh(proof)
    return proof
