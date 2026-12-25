"""
Metadata suggestions (SPEC-submissions, AI; task S8).

The author starts an extraction from the draft's manuscript file. The run goes
through the gateway (audience AUTHOR, the file as input), and its output in
the ledger is the suggestion: nothing reaches the draft until the author
accepts, edits or discards each part. The choice is recorded on the run.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.ai_gateway import gateway
from app.ai_gateway.ledger import record_disposition
from app.core.errors import problem
from app.events import Actor, emit
from app.files.types import PDF
from app.models.ai_job import AIJob, AIJobStatus, AIJobType
from app.models.ai_run import AIRun, AIRunStatus, Audience, Disposition
from app.models.domain_event import ActorType
from app.models.file import FileComponent, FileStage
from app.models.manuscript_text import ManuscriptText
from app.models.user import User
from app.services.task_queue import enqueue
from app.submissions import service
from app.submissions import validators as v
from app.submissions.catalog import KEYWORDS_MAX, REFERENCE_MAX, REFERENCES_MAX
from app.submissions.events import SUGGESTION_REVIEWED

ASSISTANT = "METADATA_EXTRACTION"
CONTRIBUTORS_MAX = 100

# ── Parsing: keep what is valid, drop the rest, never fail the whole run ────


def _clean_text(value: Any, check) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return check(value)
    except ValueError:
        return None


def _contributor(raw: Any) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = raw.get("display_name") or " ".join(
        p for p in (raw.get("given_name"), raw.get("family_name")) if isinstance(p, str)
    )
    if not isinstance(name, str) or not name.strip():
        return None
    email = raw.get("email")
    affiliations = [
        a.strip()[:500]
        for a in raw.get("affiliations") or []
        if isinstance(a, str) and a.strip()
    ]
    return {
        "given_name": raw["given_name"].strip()[:200]
        if isinstance(raw.get("given_name"), str)
        else None,
        "family_name": raw["family_name"].strip()[:200]
        if isinstance(raw.get("family_name"), str)
        else None,
        "display_name": name.strip()[:300],
        "email": email.strip() if isinstance(email, str) and "@" in email else None,
        # Always unverified: only an ORCID sign-in verifies an iD (R4).
        "orcid_id": _clean_text(raw.get("orcid_id"), v.check_orcid),
        "affiliations": affiliations[:10],
        "is_corresponding": raw.get("is_corresponding") is True,
    }


def parse_suggestions(output: str | None) -> dict[str, Any]:
    """The model's JSON, reduced to valid values."""
    text = (output or "").strip()
    for fence in ("```json", "```"):
        text = text.removeprefix(fence)
    text = text.removesuffix("```").strip()
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    keywords = [
        k.strip()
        for k in raw.get("keywords") or []
        if isinstance(k, str) and 0 < len(k.strip()) <= 100
    ]
    references = [
        r.strip()
        for r in raw.get("references") or []
        if isinstance(r, str) and 0 < len(r.strip()) <= REFERENCE_MAX
    ]
    contributors = [c for c in map(_contributor, raw.get("contributors") or []) if c]
    corresponding = [c for c in contributors if c["is_corresponding"]]
    if len(corresponding) > 1:
        for c in contributors:
            c["is_corresponding"] = False
    return {
        "title": _clean_text(raw.get("title"), v.check_title),
        "abstract": _clean_text(raw.get("abstract"), v.check_abstract),
        "keywords": keywords[:KEYWORDS_MAX],
        "contributors": contributors[:CONTRIBUTORS_MAX],
        "references": references[:REFERENCES_MAX],
    }


# ── Starting a run ──────────────────────────────────────────────────────────


async def start_extraction(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> AIJob:
    m, version, _ = await service.editable(db, manuscript_id, user)
    files = [
        f
        for f in await service.list_draft_files(db, m, version)
        if f.stage == FileStage.SUBMISSION and f.component == FileComponent.MANUSCRIPT
    ]
    if not files:
        raise problem(
            422,
            "no-manuscript-file",
            "No Manuscript File",
            "Upload the manuscript first",
        )
    source = next((f for f in files if f.media_type == PDF), files[0])
    fields = {
        "assistant": ASSISTANT,
        "audience": Audience.AUTHOR,
        "requester_type": ActorType.USER,
        "requester_id": user.id,
        "journal_id": m.journal_id,
        "manuscript_id": m.id,
        "version_id": version.id,
        "input_file_id": source.id,
    }
    # Refused here as a 403 (SPEC-ai-gateway R2); the task checks again.
    await run_in_threadpool(lambda: gateway.check(**fields))

    job = AIJob(
        manuscript_id=m.id,
        job_type=AIJobType.METADATA_EXTRACT,
        status=AIJobStatus.PENDING,
    )
    db.add(job)
    await db.flush()  # its id

    from app.workers.ai_tasks import extract_metadata

    enqueue(
        db,
        extract_metadata,
        str(job.id),
        str(m.id),
        source.storage_key,
        None,
        None,
        str(user.id),
        str(source.id),
        str(version.id),
    )
    await db.commit()
    await db.refresh(job)
    return job


# ── Reading and reviewing ───────────────────────────────────────────────────


async def _latest_run(
    db: AsyncSession, manuscript_id: uuid.UUID, version_id: uuid.UUID
) -> AIRun | None:
    return (
        await db.execute(
            select(AIRun)
            .where(
                AIRun.manuscript_id == manuscript_id,
                AIRun.version_id == version_id,
                AIRun.assistant == ASSISTANT,
                AIRun.audience == Audience.AUTHOR,
                AIRun.status == AIRunStatus.SUCCEEDED,
            )
            .order_by(AIRun.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def latest_suggestion(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> tuple[AIRun, dict[str, Any]]:
    m = await service.own_manuscript(db, manuscript_id, user)
    version = await service.current_version(db, m)
    run = await _latest_run(db, m.id, version.id)
    if run is None:
        raise problem(
            404, "not-found", "Not Found", "No suggestions for this version yet"
        )
    return run, parse_suggestions(run.output)


def _decide(choice: dict | None, suggested: Any) -> tuple[str, Any]:
    """('accept' | 'edit' | 'discard', the value to apply)."""
    if choice is None:
        return "discard", None
    action = choice["action"]
    if action == "accept":
        return action, suggested
    if action == "edit":
        return action, choice.get("value")
    return "discard", None


async def review(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    user: User,
    run_id: uuid.UUID,
    choices: dict[str, Any],
) -> Disposition:
    """
    Apply what the author accepted or edited, record the run's disposition and
    an event. Fields left out count as discarded. All in one transaction: if a
    part is refused, none of it is saved.
    """
    m, version, settings = await service.editable(db, manuscript_id, user)
    run = await db.get(AIRun, run_id)
    if (
        run is None
        or run.manuscript_id != m.id
        or run.version_id != version.id
        or run.assistant != ASSISTANT
        or run.status != AIRunStatus.SUCCEEDED
    ):
        raise problem(404, "not-found", "Not Found", "No such suggestion")
    if run.disposition != Disposition.PENDING:
        raise problem(
            409,
            "already-reviewed",
            "Already Reviewed",
            "These suggestions were already reviewed",
        )
    suggested = parse_suggestions(run.output)
    actions: list[str] = []

    # Title, abstract, keywords → the primary-language text row
    language = settings.primary_language or "und"
    text_updates = {}
    for field in ("title", "abstract", "keywords"):
        if suggested[field] in (None, []):
            continue
        action, value = _decide(choices.get(field), suggested[field])
        actions.append(action)
        if action != "discard":
            text_updates[field] = value
    if text_updates:
        row = (
            await db.execute(
                select(ManuscriptText).where(
                    ManuscriptText.manuscript_id == m.id,
                    ManuscriptText.language == language,
                )
            )
        ).scalar_one_or_none()
        current = {
            "title": row.title if row else None,
            "abstract": row.abstract if row else None,
            "keywords": row.keywords if row else None,
        }
        await service.write_text(
            db, m, settings, language, **{**current, **text_updates}
        )

    # Contributors → appended after the ones already entered
    picked = []
    contributor_choices = choices.get("contributors") or []
    for i, suggestion in enumerate(suggested["contributors"]):
        choice = contributor_choices[i] if i < len(contributor_choices) else None
        action, value = _decide(choice, suggestion)
        actions.append(action)
        if action != "discard":
            picked.append(value)
    if picked:
        existing = await service.list_contributors(db, m.id)
        has_corresponding = any(c.is_corresponding for c in existing)
        rows = [
            {
                "given_name": c.given_name,
                "family_name": c.family_name,
                "display_name": c.display_name,
                "email": c.email,
                "orcid_id": c.orcid_id,
                "credit_roles": list(c.credit_roles),
                "is_corresponding": c.is_corresponding,
                "affiliations": [
                    {"name": a.name, "ror_id": a.ror_id} for a in c.affiliations
                ],
            }
            for c in existing
        ]
        for p in picked:
            corresponding = bool(p.get("is_corresponding")) and not has_corresponding
            has_corresponding = has_corresponding or corresponding
            rows.append(
                {
                    **{
                        k: p.get(k)
                        for k in (
                            "given_name",
                            "family_name",
                            "display_name",
                            "email",
                            "orcid_id",
                        )
                    },
                    "credit_roles": [],
                    "is_corresponding": corresponding,
                    "affiliations": [
                        a if isinstance(a, dict) else {"name": a, "ror_id": None}
                        for a in p.get("affiliations") or []
                    ],
                }
            )
        await service.write_contributors(db, m, version, user, rows)

    # References → appended
    reference_choices = choices.get("references") or []
    new_refs = []
    for i, suggestion in enumerate(suggested["references"]):
        choice = reference_choices[i] if i < len(reference_choices) else None
        action, value = _decide(choice, suggestion)
        actions.append(action)
        if action != "discard":
            new_refs.append(value)
    if new_refs:
        service.write_references(m, [*(m.reference_list or []), *new_refs])

    if actions and all(a == "accept" for a in actions):
        disposition = Disposition.KEPT
    elif not actions or all(a == "discard" for a in actions):
        disposition = Disposition.DISCARDED
    else:
        disposition = Disposition.EDITED
    await record_disposition(db, run.id, disposition, by=user.id)
    emit(
        db,
        SUGGESTION_REVIEWED,
        actor=Actor.user(user.id),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={
            "run_id": run.id,
            "kept": actions.count("accept"),
            "edited": actions.count("edit"),
            "discarded": actions.count("discard"),
        },
    )
    await db.commit()
    return disposition
