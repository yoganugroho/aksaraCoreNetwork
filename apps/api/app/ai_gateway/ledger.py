"""
Writing the ledger (SPEC-ai-gateway R4). Each new row is committed in its own
short transaction on its own session, so a refused or failed call is
recorded even when the caller's transaction rolls back.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import create_engine, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.models.ai_run import AIRun, Disposition

_sessions: sessionmaker[Session] | None = None


def sessions() -> sessionmaker[Session]:
    global _sessions
    if _sessions is None:
        _sessions = sessionmaker(
            create_engine(settings.database_url_sync, pool_pre_ping=True)
        )
    return _sessions


def record(**fields: Any) -> uuid.UUID:
    """Insert one row and commit it; returns its id."""
    run_id = uuid.uuid4()
    with sessions()() as db:
        db.add(AIRun(id=run_id, **fields))
        db.commit()
    return run_id


async def record_disposition(
    db: AsyncSession, run_id: uuid.UUID, disposition: Disposition, *, by: uuid.UUID
) -> bool:
    """
    Record what a human did with a run's output. Called by the assistant's
    module, on its own session, so it commits with the human's action.
    Touches only the disposition fields; setting the current value again
    changes nothing. Returns whether the row changed.
    """
    if disposition == Disposition.PENDING:
        raise ValueError("a disposition can't be set back to PENDING")
    current = await db.scalar(select(AIRun.disposition).where(AIRun.id == run_id))
    if current is None:
        raise LookupError(f"no AI run {run_id}")
    if current == disposition:
        return False
    await db.execute(
        update(AIRun)
        .where(AIRun.id == run_id)
        .values(
            disposition=disposition,
            disposition_by=by,
            disposition_at=datetime.now(UTC),
        )
    )
    return True
