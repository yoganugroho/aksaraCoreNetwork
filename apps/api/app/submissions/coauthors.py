"""
Co-author confirmation (SPEC-submissions R5, task S6; journal toggle).

Submitting asks every co-author by email, with an action token valid for 14
days, and the draft can't be changed while anyone is still asked. The last
confirmation finishes the submission. A decline or an expired link returns
the draft to the submitter, who is told why. The submitter can resend a
link, or cancel the wait to make changes; cancelling voids every open link.
"""

from __future__ import annotations

import uuid

from sqlalchemy import and_, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings as app_settings
from app.core.errors import problem
from app.events import Actor, emit
from app.journal_setup.service import JournalSettings, get_journal_settings
from app.models.action_token import ActionToken
from app.models.contributor import Confirmation, Contributor
from app.models.manuscript import Manuscript
from app.models.manuscript_text import ManuscriptText
from app.models.user import User
from app.notifications.types import NotificationType
from app.services.action_tokens import (
    TokenInvalid,
    issue_action_token,
    peek_action_token,
    redeem_action_token,
    revoke_action_tokens,
)
from app.services.notification_service import notify
from app.submissions import service
from app.submissions.events import COAUTHOR_CONFIRMED, COAUTHOR_DECLINED
from app.submissions.validators import Failure

PURPOSE = "submissions.coauthor_confirmation"
EXPIRED_REASON = "The link expired without an answer."

# ── Who is asked ────────────────────────────────────────────────────────────


def to_ask(contributors: list[Contributor], submitter: User) -> list[Contributor]:
    """Every contributor but the submitter's own row (linked, or with their email)."""
    own = submitter.email.lower()
    return [
        c
        for c in contributors
        if c.user_id != submitter.id and (c.email or "").lower() != own
    ]


def missing_emails(contributors: list[Contributor]) -> list[Failure]:
    return [
        Failure(
            "contributors",
            f"contributors.{c.position - 1}.email",
            "This journal asks co-authors to confirm by email: add their email",
        )
        for c in contributors
        if not c.email
    ]


async def _title(db: AsyncSession, m: Manuscript, settings: JournalSettings) -> str:
    text = (
        await db.execute(
            select(ManuscriptText.title).where(
                ManuscriptText.manuscript_id == m.id,
                ManuscriptText.language == settings.primary_language,
            )
        )
    ).scalar_one_or_none()
    return text or ""


async def _ask(
    db: AsyncSession,
    c: Contributor,
    submitter: User,
    title: str,
    settings: JournalSettings,
) -> None:
    token = issue_action_token(db, purpose=PURPOSE, subject_id=c.id, email=c.email)
    await notify(
        db,
        type=NotificationType.SUBMISSIONS_COAUTHOR_REQUEST,
        recipient=c.email,
        context={
            "name": c.display_name,
            "submitter_name": submitter.full_name,
            "title": title,
            "journal_name": settings.name,
            "confirm_url": f"{app_settings.public_web_url}/confirm-authorship?token={token}",
        },
        journal_id=settings.journal_id,
    )


async def start_wait(
    db: AsyncSession,
    m: Manuscript,
    settings: JournalSettings,
    texts: list[ManuscriptText],
    submitter: User,
    coauthors: list[Contributor],
) -> None:
    title = (
        next((t.title for t in texts if t.language == settings.primary_language), "")
        or ""
    )
    for c in coauthors:
        await revoke_action_tokens(db, purpose=PURPOSE, subject_id=c.id)
        c.confirmation = Confirmation.PENDING.value
        await _ask(db, c, submitter, title, settings)


async def is_waiting(db: AsyncSession, manuscript_id: uuid.UUID) -> bool:
    found = await db.execute(
        select(Contributor.id)
        .where(
            Contributor.manuscript_id == manuscript_id,
            Contributor.confirmation == Confirmation.PENDING.value,
        )
        .limit(1)
    )
    return found.first() is not None


async def end_wait(db: AsyncSession, m: Manuscript) -> None:
    """Void every open link and clear PENDING, so the draft can be changed."""
    for c in await service.list_contributors(db, m.id):
        await revoke_action_tokens(db, purpose=PURPOSE, subject_id=c.id)
        if c.confirmation == Confirmation.PENDING.value:
            c.confirmation = None


async def _tell_submitter(
    db: AsyncSession, m: Manuscript, c: Contributor, reason: str | None
) -> None:
    settings = await get_journal_settings(db, m.journal_id)
    submitter = await db.get(User, m.owner_id)
    await notify(
        db,
        type=NotificationType.SUBMISSIONS_COAUTHOR_DECLINED,
        recipient=submitter,
        context={
            "name": submitter.full_name,
            "coauthor_name": c.display_name,
            "title": await _title(db, m, settings),
            "journal_name": settings.name,
            "reason": reason or "",
        },
        journal_id=m.journal_id,
        link_path=f"/dashboard/submissions/{m.id}/edit",
    )


# ── The submitter: resend, cancel ───────────────────────────────────────────


async def _waiting_manuscript(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> Manuscript:
    m = await service.own_manuscript(db, manuscript_id, user)
    if not await is_waiting(db, m.id):
        raise problem(
            409, "not-waiting", "Not Waiting", "This draft isn't waiting for co-authors"
        )
    return m


async def resend(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, contributor_id: uuid.UUID
) -> None:
    m = await _waiting_manuscript(db, manuscript_id, user)
    c = await db.get(Contributor, contributor_id)
    if (
        c is None
        or c.manuscript_id != m.id
        or c.confirmation != Confirmation.PENDING.value
    ):
        raise problem(
            404, "not-found", "Not Found", "No co-author waiting with that id"
        )
    settings = await get_journal_settings(db, m.journal_id)
    await revoke_action_tokens(db, purpose=PURPOSE, subject_id=c.id)
    await _ask(db, c, user, await _title(db, m, settings), settings)
    await db.commit()


async def cancel(db: AsyncSession, manuscript_id: uuid.UUID, user: User) -> None:
    m = await _waiting_manuscript(db, manuscript_id, user)
    await end_wait(db, m)
    await db.commit()


# ── The co-author: look, confirm, decline ───────────────────────────────────


async def _contributor_of(
    db: AsyncSession, token: ActionToken
) -> tuple[Contributor, Manuscript]:
    c = await db.get(Contributor, token.subject_id)
    if c is None or c.confirmation != Confirmation.PENDING.value:
        raise TokenInvalid
    return c, await db.get(Manuscript, c.manuscript_id)


async def _answer(db: AsyncSession, token: str) -> tuple[Contributor, Manuscript]:
    """Lock the manuscript, then use the link. Co-authors answering at the same
    moment take turns, so the last one sees that everyone else has answered. In
    the other order, an answer and a withdrawal could each wait for the other."""
    row = await peek_action_token(db, token=token, purpose=PURPOSE)
    c = await db.get(Contributor, row.subject_id)
    if c is None:
        raise TokenInvalid
    await db.get(
        Manuscript, c.manuscript_id, with_for_update=True, populate_existing=True
    )
    row = await redeem_action_token(db, token=token, purpose=PURPOSE)
    await db.refresh(c)
    return await _contributor_of(db, row)


async def peek(db: AsyncSession, token: str) -> dict:
    """What the co-author sees before answering: title, journal, submitter."""
    row = await peek_action_token(db, token=token, purpose=PURPOSE)
    c, m = await _contributor_of(db, row)
    settings = await get_journal_settings(db, m.journal_id)
    submitter = await db.get(User, m.owner_id)
    return {
        "contributor_name": c.display_name,
        "title": await _title(db, m, settings),
        "journal_name": settings.name,
        "submitter_name": submitter.full_name,
    }


async def confirm(db: AsyncSession, token: str, signed_in: User | None) -> bool:
    """Returns whether this confirmation finished the submission."""
    c, m = await _answer(db, token)
    c.confirmation = Confirmation.CONFIRMED.value
    if signed_in is not None and signed_in.is_verified:
        c.user_id = signed_in.id  # the link reached them, and they are signed in
    emit(
        db,
        COAUTHOR_CONFIRMED,
        actor=Actor.user(signed_in.id) if signed_in else Actor.system(),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"contributor_id": c.id},
    )
    await db.flush()

    finished = not await is_waiting(db, m.id)
    if finished:
        from app.submissions.submit import _texts, finish

        submitter = await db.get(User, m.owner_id)
        version = await service.current_version(db, m)
        settings = await get_journal_settings(db, m.journal_id)
        contributors = await service.list_contributors(db, m.id)
        await finish(
            db, m, version, settings, submitter, await _texts(db, m), contributors
        )
    await db.commit()
    return finished


async def decline(db: AsyncSession, token: str, reason: str | None) -> None:
    c, m = await _answer(db, token)
    c.confirmation = Confirmation.DECLINED.value
    await end_wait(db, m)
    emit(
        db,
        COAUTHOR_DECLINED,
        actor=Actor.system(),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"contributor_id": c.id},
    )
    await _tell_submitter(db, m, c, reason)
    await db.commit()


# ── Expiry (a daily beat task) ──────────────────────────────────────────────


async def expire_waits(db: AsyncSession) -> int:
    """Return every draft with a co-author whose link expired unanswered."""
    from datetime import UTC, datetime

    open_link = exists().where(
        and_(
            ActionToken.purpose == PURPOSE,
            ActionToken.subject_id == Contributor.id,
            ActionToken.used_at.is_(None),
            ActionToken.revoked_at.is_(None),
            ActionToken.expires_at > datetime.now(UTC),
        )
    )
    stale = (
        await db.execute(
            select(Contributor).where(
                Contributor.confirmation == Confirmation.PENDING.value, ~open_link
            )
        )
    ).scalars()
    done = set()
    for c in stale:
        if c.manuscript_id in done:
            continue
        done.add(c.manuscript_id)
        m = await db.get(Manuscript, c.manuscript_id)
        await end_wait(db, m)
        await _tell_submitter(db, m, c, EXPIRED_REASON)
    await db.commit()
    return len(done)
