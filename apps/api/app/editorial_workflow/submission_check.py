"""
The AI submission check (SPEC-editorial-workflow AI section, task W5).

The handling editor or an EIC starts it (decision 4: never on its own). A
worker runs one call through the gateway with audience STAFF and the latest
submitted version's MANUSCRIPT as the input file; the run's output in the
ledger is the flags. The editor keeps or discards each flag, and the run's
disposition follows: all kept KEPT, all discarded DISCARDED, else EDITED.

Flags are staff only and change nothing: no state move, no blocked action.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.ai_gateway import gateway
from app.ai_gateway.ledger import record_disposition
from app.ai_gateway.prompts import get_prompt
from app.ai_gateway.providers import ChatRequest
from app.core.errors import problem
from app.editorial_workflow import desk
from app.editorial_workflow.actions import act_on
from app.files.service import FileService
from app.files.types import PDF
from app.models.ai_run import AIRun, AIRunStatus, Audience, Disposition
from app.models.domain_event import ActorType
from app.models.file import File, FileComponent, FileStage
from app.models.journal import Journal
from app.models.manuscript import Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.submission_check_review import SubmissionCheckReview
from app.models.user import User
from app.services.task_queue import enqueue

ASSISTANT = "SUBMISSION_CHECK"
TEMPLATE_ID = "submission_check.system"
GROUPS = ("completeness", "scope", "format")
FLAGS_MAX = 30
MESSAGE_MAX = 500
EVIDENCE_MAX = 300
TEXT_MAX = 60_000  # characters of manuscript text sent
GUIDE_MAX = 10_000  # characters of scope, and of guidelines

# ── Pure: the prompt and the answer ─────────────────────────────────────────


def word_count(text: str) -> int:
    return len(re.findall(r"\w+", text))


def build_prompt(text: str, *, scope: str | None, author_guidelines: str | None) -> str:
    def block(value: str | None) -> str:
        return (value or "").strip()[:GUIDE_MAX] or "(The journal gives none.)"

    return (
        f"Journal scope:\n{block(scope)}\n\n"
        f"Author guidelines:\n{block(author_guidelines)}\n\n"
        f"Word count (counted by the system): {word_count(text)}\n\n"
        f"Manuscript text:\n{text[:TEXT_MAX]}"
    )


def _flag(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or raw.get("group") not in GROUPS:
        return None
    message = raw.get("message")
    if not isinstance(message, str) or not message.strip():
        return None
    evidence = raw.get("evidence")
    evidence = evidence.strip()[:EVIDENCE_MAX] if isinstance(evidence, str) else None
    return {
        "group": raw["group"],
        "message": message.strip()[:MESSAGE_MAX],
        "evidence": evidence or None,
    }


def parse_flags(output: str | None) -> list[dict[str, Any]]:
    """The model's flags, keeping the valid ones; never fails."""
    text = (output or "").strip()
    for fence in ("```json", "```"):
        text = text.removeprefix(fence)
    text = text.removesuffix("```").strip()
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        return []
    items = raw.get("flags") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return []
    return [f for f in map(_flag, items) if f][:FLAGS_MAX]


def disposition_of(choices: list[str]) -> Disposition:
    if all(c == "keep" for c in choices):
        return Disposition.KEPT
    if all(c == "discard" for c in choices):
        return Disposition.DISCARDED
    return Disposition.EDITED


# ── Starting a check ────────────────────────────────────────────────────────


async def _latest_submitted(db: AsyncSession, m: Manuscript) -> ManuscriptVersion:
    version = (
        await db.execute(
            select(ManuscriptVersion)
            .where(
                ManuscriptVersion.manuscript_id == m.id,
                ManuscriptVersion.submitted_at.is_not(None),
            )
            .order_by(ManuscriptVersion.number.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if version is None:  # staff never see a draft; kept for safety
        raise problem(404, "not-found", "Not Found", "No such manuscript")
    return version


def _fields(m: Manuscript, version: ManuscriptVersion, file: File, user: User):
    return {
        "assistant": ASSISTANT,
        "audience": Audience.STAFF,
        "requester_type": ActorType.USER,
        "requester_id": user.id,
        "journal_id": m.journal_id,
        "manuscript_id": m.id,
        "version_id": version.id,
        "input_file_id": file.id,
    }


async def start(db: AsyncSession, manuscript_id: uuid.UUID, user: User) -> None:
    """Check the policy here (a refusal is a 403) and queue the run."""
    m, _ = await act_on(db, manuscript_id, user, desk.DESK_REVIEW, lock=False)
    version = await _latest_submitted(db, m)
    files = [
        f
        for f in await FileService(db).list_files(
            m.id, version_id=version.id, stage=FileStage.SUBMISSION
        )
        if f.component == FileComponent.MANUSCRIPT
    ]
    if not files:
        raise problem(
            422,
            "no-manuscript-file",
            "No Manuscript File",
            "This version has no manuscript file to check",
        )
    source = next((f for f in files if f.media_type == PDF), files[0])
    fields = _fields(m, version, source, user)
    await run_in_threadpool(lambda: gateway.check(**fields))

    from app.workers.workflow_tasks import run_submission_check

    enqueue(
        db,
        run_submission_check,
        str(m.id),
        str(version.id),
        str(source.id),
        str(user.id),
        str(uuid.uuid4()),
    )
    await db.commit()


def run_sync(
    db: Session,
    manuscript_id: uuid.UUID,
    version_id: uuid.UUID,
    file_id: uuid.UUID,
    requester_id: uuid.UUID,
    check_id: uuid.UUID | None = None,
) -> None:
    """The worker's part: read the file, make the one call. The gateway
    records the run, refused, failed or succeeded, with `check_id` as its job:
    a task sent twice finds it and stops."""
    from app.ai_review.text import extract_text
    from app.services.storage_service import StorageService

    if check_id and db.scalar(select(AIRun.id).where(AIRun.job_id == check_id)):
        return
    m = db.get(Manuscript, manuscript_id)
    file = db.get(File, file_id)
    journal = db.get(Journal, m.journal_id)
    data = StorageService().download_to_bytes(file.storage_key)
    text = extract_text(data, file.original_filename).get("full_text", "")
    template = get_prompt(TEMPLATE_ID)
    with gateway.context(
        assistant=ASSISTANT,
        audience=Audience.STAFF,
        requester_type=ActorType.USER,
        requester_id=requester_id,
        job_id=check_id,
        journal_id=m.journal_id,
        manuscript_id=m.id,
        version_id=version_id,
        input_file_id=file.id,
    ):
        gateway.run(
            ChatRequest(
                model="",  # the journal's configured model
                system_prompt=template.text,
                prompt=build_prompt(
                    text,
                    scope=journal.scope,
                    author_guidelines=journal.author_guidelines,
                ),
                template_id=template.id,
            ),
            template=template,
        )


# ── Reading and reviewing ───────────────────────────────────────────────────


async def _latest_run(
    db: AsyncSession, m: Manuscript, version: ManuscriptVersion
) -> AIRun | None:
    return (
        await db.execute(
            select(AIRun)
            .where(
                AIRun.manuscript_id == m.id,
                AIRun.version_id == version.id,
                AIRun.assistant == ASSISTANT,
                AIRun.audience == Audience.STAFF,
            )
            .order_by(AIRun.created_at.desc(), AIRun.id)
            .limit(1)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def latest(db: AsyncSession, m: Manuscript) -> dict[str, Any] | None:
    """The latest check of the latest submitted version, for staff: its
    status, flags and the editor's choices; None when none ran."""
    version = await _latest_submitted(db, m)
    run = await _latest_run(db, m, version)
    if run is None:
        return None
    review = await db.get(SubmissionCheckReview, run.id)
    return {
        "run_id": run.id,
        "version_number": version.number,
        "status": run.status.value,
        "reason": run.reason,
        "created_at": run.created_at,
        "flags": parse_flags(run.output) if run.status == AIRunStatus.SUCCEEDED else [],
        "disposition": run.disposition.value,
        "choices": review.choices if review else None,
    }


async def view(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> dict[str, Any] | None:
    m, _ = await act_on(db, manuscript_id, user, desk.DESK_REVIEW, lock=False)
    return await latest(db, m)


async def review(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    user: User,
    run_id: uuid.UUID,
    choices: list[str],
) -> Disposition:
    m, _ = await act_on(db, manuscript_id, user, desk.DESK_REVIEW, lock=False)
    run = await db.get(AIRun, run_id)
    if (
        run is None
        or run.manuscript_id != m.id
        or run.assistant != ASSISTANT
        or run.audience != Audience.STAFF
        or run.status != AIRunStatus.SUCCEEDED
    ):
        raise problem(404, "not-found", "Not Found", "No such submission check")
    if await db.get(SubmissionCheckReview, run.id) is not None:
        raise problem(
            409,
            "already-reviewed",
            "Already Reviewed",
            "This check's flags were already reviewed",
        )
    flags = parse_flags(run.output)
    if len(choices) != len(flags):
        raise problem(
            422,
            "validation",
            "Invalid Review",
            f"Give one choice for each of the {len(flags)} flags",
        )
    disposition = disposition_of(choices)
    db.add(SubmissionCheckReview(run_id=run.id, choices=choices, reviewed_by=user.id))
    await record_disposition(db, run.id, disposition, by=user.id)
    await db.commit()
    return disposition
