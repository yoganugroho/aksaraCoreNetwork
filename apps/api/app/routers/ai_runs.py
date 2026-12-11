"""
Reading the AI ledger (SPEC-ai-gateway R4). Each view has its own schema.

    GET /journals/{journal_id}/ai-runs      manager, editor-in-chief: runs and monthly totals
    GET /manuscripts/{manuscript_id}/ai-runs the author: what ran, when, where
    GET /ai-runs/mine                        personal-mode runs, and jobs from before the ledger

Newest first; `before` is the id of the last row of the previous page.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, case, exists, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import CurrentUser, JournalAccess, require_journal_role
from app.models.ai_job import AIJob
from app.models.ai_run import AIRun, AIRunStatus
from app.models.journal_membership import RoleEnum
from app.models.manuscript import Manuscript
from app.schemas.ai_run import (
    AIRunAuthorRead,
    AIRunRead,
    AuthorAIRunPage,
    JournalAIRunPage,
    MonthlyTotal,
    MyAIRunPage,
    PreLedgerJob,
)
from app.submissions.service import problem

journal_router = APIRouter(prefix="/journals/{journal_id}/ai-runs", tags=["ai-runs"])
manuscript_router = APIRouter(
    prefix="/manuscripts/{manuscript_id}/ai-runs", tags=["ai-runs"]
)
mine_router = APIRouter(prefix="/ai-runs", tags=["ai-runs"])

Db = Annotated[AsyncSession, Depends(get_db)]
LedgerReader = Annotated[
    JournalAccess,
    Depends(require_journal_role(RoleEnum.JOURNAL_MANAGER, RoleEnum.EDITOR_IN_CHIEF)),
]
Limit = Annotated[int, Query(ge=1, le=100)]
Before = Annotated[
    uuid.UUID | None, Query(description="next_cursor of the previous page")
]


def _not_found(what: str) -> HTTPException:
    return problem(404, "not-found", "Not Found", f"{what} not found")


async def _page(
    db: AsyncSession, query: Select, before: uuid.UUID | None, limit: int
) -> tuple[list[AIRun], uuid.UUID | None]:
    """One page of `query` (already scoped to what the caller may see)."""
    if before is not None:
        cursor = (
            await db.execute(query.where(AIRun.id == before).limit(1))
        ).scalar_one_or_none()
        if cursor is None:
            raise _not_found("Cursor")
        query = query.where(
            tuple_(AIRun.created_at, AIRun.id) < tuple_(cursor.created_at, cursor.id)
        )
    query = query.order_by(AIRun.created_at.desc(), AIRun.id.desc()).limit(limit + 1)
    rows = list((await db.execute(query)).scalars())
    if len(rows) > limit:
        return rows[:limit], rows[limit - 1].id
    return rows, None


# ---------------------------------------------------------------- journal view


@journal_router.get("", response_model=JournalAIRunPage)
async def journal_runs(
    access: LedgerReader,
    db: Db,
    assistant: str | None = None,
    manuscript_id: uuid.UUID | None = None,
    run_status: Annotated[AIRunStatus | None, Query(alias="status")] = None,
    created_from: Annotated[datetime | None, Query(alias="from")] = None,
    created_to: Annotated[
        datetime | None, Query(alias="to", description="Exclusive")
    ] = None,
    before: Before = None,
    limit: Limit = 50,
) -> JournalAIRunPage:
    """The journal's runs, newest first, with monthly totals per assistant."""
    conditions = [AIRun.journal_id == access.journal.id]
    if assistant is not None:
        conditions.append(AIRun.assistant == assistant)
    if manuscript_id is not None:
        conditions.append(AIRun.manuscript_id == manuscript_id)
    if run_status is not None:
        conditions.append(AIRun.status == run_status)
    if created_from is not None:
        conditions.append(AIRun.created_at >= created_from)
    if created_to is not None:
        conditions.append(AIRun.created_at < created_to)

    rows, next_cursor = await _page(db, select(AIRun).where(*conditions), before, limit)

    month = func.to_char(func.timezone("UTC", AIRun.created_at), "YYYY-MM")
    totals = await db.execute(
        select(
            month.label("month"),
            AIRun.assistant,
            func.count().label("runs"),
            func.coalesce(func.sum(AIRun.tokens_in), 0).label("tokens_in"),
            func.coalesce(func.sum(AIRun.tokens_out), 0).label("tokens_out"),
            func.coalesce(func.sum(AIRun.cost_usd), 0).label("cost_usd"),
            func.sum(case((AIRun.cost_usd.is_(None), 1), else_=0)).label(
                "runs_without_cost"
            ),
        )
        .where(*conditions)
        .group_by(month, AIRun.assistant)
        .order_by(month.desc(), AIRun.assistant)
    )
    return JournalAIRunPage(
        items=[AIRunRead.model_validate(r) for r in rows],
        next_cursor=next_cursor,
        totals=[MonthlyTotal.model_validate(t._asdict()) for t in totals],
    )


# ----------------------------------------------------------------- author view


@manuscript_router.get("", response_model=AuthorAIRunPage)
async def manuscript_runs(
    manuscript_id: uuid.UUID,
    user: CurrentUser,
    db: Db,
    before: Before = None,
    limit: Limit = 50,
) -> AuthorAIRunPage:
    """
    The author's view of every run on their manuscript. Until `submissions`
    adds contributors, the author is the submitter; anyone else gets 404
    (staff read the journal view).
    """
    manuscript = await db.get(Manuscript, manuscript_id)
    if manuscript is None or manuscript.owner_id != user.id:
        raise _not_found("Manuscript")
    rows, next_cursor = await _page(
        db, select(AIRun).where(AIRun.manuscript_id == manuscript_id), before, limit
    )
    return AuthorAIRunPage(
        items=[AIRunAuthorRead.model_validate(r) for r in rows],
        next_cursor=next_cursor,
    )


# ------------------------------------------------------------------------ mine


@mine_router.get("/mine", response_model=MyAIRunPage)
async def my_runs(
    user: CurrentUser, db: Db, before: Before = None, limit: Limit = 50
) -> MyAIRunPage:
    """
    The caller's personal-mode runs, newest first. On the first page, also
    their jobs from before the ledger: jobs older than its first row that
    have no rows of their own (domain-model decision 5: no rows are
    invented for them).
    """
    rows, next_cursor = await _page(
        db,
        select(AIRun).where(AIRun.journal_id.is_(None), AIRun.requester_id == user.id),
        before,
        limit,
    )
    old_jobs: list[PreLedgerJob] = []
    if before is None:
        ledger_start = await db.scalar(select(func.min(AIRun.created_at)))
        query = (
            select(AIJob)
            .join(Manuscript, Manuscript.id == AIJob.manuscript_id)
            .where(
                Manuscript.owner_id == user.id,
                Manuscript.journal_id.is_(None),
                ~exists().where(AIRun.job_id == AIJob.id),
            )
            .order_by(AIJob.created_at.desc())
        )
        if ledger_start is not None:
            query = query.where(AIJob.created_at < ledger_start)
        old_jobs = [
            PreLedgerJob(
                job_id=j.id,
                manuscript_id=j.manuscript_id,
                job_type=j.job_type,
                status=j.status,
                provider=j.provider,
                model=j.model,
                tokens_in=j.cost_tokens_input,
                tokens_out=j.cost_tokens_output,
                created_at=j.created_at,
            )
            for j in (await db.execute(query)).scalars()
        ]
    return MyAIRunPage(
        items=[AIRunRead.model_validate(r) for r in rows],
        next_cursor=next_cursor,
        before_ledger=old_jobs,
    )
