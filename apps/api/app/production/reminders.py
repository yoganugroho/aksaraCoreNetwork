"""
The author reminder (SPEC-production R5; task T5), run once a day.

A copyedit round still open, or a proof still waiting for the author, 7 days
after it was sent gets one reminder to the author. `reminded_at` records it,
so running twice sends nothing new.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.manuscript import Manuscript
from app.models.production import CopyeditRound, Proof
from app.notifications.types import NotificationType
from app.production.catalog import REMIND_AUTHOR_AFTER
from app.production.notices import tell_authors


@dataclass
class Sent:
    copyedit: int = 0
    proof: int = 0


async def send_reminders(db: AsyncSession, now: datetime | None = None) -> Sent:
    now = now or datetime.now(UTC)
    due = now - REMIND_AUTHOR_AFTER
    sent = Sent()
    rounds = await db.execute(
        select(CopyeditRound, Manuscript)
        .join(Manuscript, Manuscript.id == CopyeditRound.manuscript_id)
        .where(
            CopyeditRound.status == "OPEN",
            CopyeditRound.reminded_at.is_(None),
            CopyeditRound.sent_at <= due,
        )
        .with_for_update(of=CopyeditRound, skip_locked=True)
    )
    for rnd, m in rounds.tuples().all():
        await tell_authors(
            db, m, NotificationType.PRODUCTION_AUTHOR_REMINDER, what="copyedited file"
        )
        rnd.reminded_at = now
        sent.copyedit += 1
    proofs = await db.execute(
        select(Proof, Manuscript)
        .join(Manuscript, Manuscript.id == Proof.manuscript_id)
        .where(
            Proof.status == "REQUESTED",
            Proof.reminded_at.is_(None),
            Proof.requested_at <= due,
        )
        .with_for_update(of=Proof, skip_locked=True)
    )
    for proof, m in proofs.tuples().all():
        await tell_authors(
            db, m, NotificationType.PRODUCTION_AUTHOR_REMINDER, what="proof"
        )
        proof.reminded_at = now
        sent.proof += 1
    await db.commit()
    return sent
