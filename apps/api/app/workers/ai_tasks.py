"""
AI pipeline tasks — Celery tasks for AI processing.

Task: run_full_review (multi-agent ReviewerIntel pipeline)
Pipeline:
    1. Download PDF from S3 / DOCX support
    2. Extract text via PyMuPDF (fitz) + DOCX
    3. Parse + save manuscript sections to DB
    4. Fetch AI provider config (BYOK)
    5. For each agent: retrieve RAG context → run agent → validate evidence → stream event
    6. Meta-reviewer synthesizes agent outputs → final decision
    7. Store ReviewComments + update AIJob + manuscript status
    8. Publish per-step SSE events to Redis
"""

from __future__ import annotations

import json
import logging
import re
import uuid as uuid_module
from functools import lru_cache
from typing import Any

from app.ai_gateway import gateway
from app.ai_gateway.prompts import get_prompt
from app.models.ai_run import Audience
from app.models.domain_event import ActorType
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Sync DB session for Celery tasks (not async)
# ---------------------------------------------------------------------------


@lru_cache
def _sync_sessions():
    """One engine per process, made on first use (so after a worker forks)."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.core.config import settings

    return sessionmaker(create_engine(settings.database_url_sync, pool_pre_ping=True))


def _get_sync_session():
    """Create a synchronous SQLAlchemy session for use inside Celery tasks."""
    return _sync_sessions()()


# ---------------------------------------------------------------------------
# Redis event publisher (for SSE streaming)
# ---------------------------------------------------------------------------


def _publish_event(job_id: str, event_type: str, payload: dict) -> None:
    """
    Publish a job progress event to Redis pub/sub channel.
    Channel: reviewerintel:job:{job_id}
    """
    try:
        import redis

        from app.core.config import settings

        r = redis.from_url(settings.redis_url, decode_responses=True)
        message = json.dumps({"event": event_type, "job_id": job_id, **payload})
        r.publish(f"reviewerintel:job:{job_id}", message)
    except Exception as e:
        logger.warning(f"[{job_id}] Failed to publish event '{event_type}': {e}")


# ---------------------------------------------------------------------------
# PDF / DOCX Text Extraction
# ---------------------------------------------------------------------------


def _extract_pdf_text(pdf_bytes: bytes) -> dict[str, str]:
    """
    Extract text from PDF and parse into academic sections.

    Returns:
        {
            "full_text": "...",
            "title": "...",
            "abstract": "...",
            "introduction": "...",
            "methodology": "...",
            "results": "...",
            "discussion": "...",
            "conclusion": "...",
            "references": "...",
        }
    """
    import fitz  # PyMuPDF

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    pages_text = []
    for page in doc:
        pages_text.append(page.get_text())
    doc.close()

    full_text = "\n".join(pages_text)
    sections = _parse_sections(full_text)
    sections["full_text"] = full_text[:50000]  # Cap at 50k chars for context window
    return sections


def _extract_docx_text(docx_bytes: bytes) -> dict[str, str]:
    """Extract text from DOCX and parse into academic sections."""
    import io

    from docx import Document

    doc = Document(io.BytesIO(docx_bytes))
    full_text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    sections = _parse_sections(full_text)
    sections["full_text"] = full_text[:50000]
    return sections


def _extract_text_for_file(file_bytes: bytes, filename: str) -> dict[str, str]:
    """Route extraction to the right parser based on file extension."""
    name_lower = (filename or "").lower()
    if name_lower.endswith(".docx"):
        return _extract_docx_text(file_bytes)
    return _extract_pdf_text(file_bytes)  # Default: treat as PDF


def _parse_sections(text: str) -> dict[str, str]:
    """
    Simple keyword-based section parser.
    Finds section boundaries by matching common academic headings.
    """
    section_patterns = {
        "abstract": r"\b(abstract)\b",
        "introduction": r"\b(introduction|background)\b",
        "methodology": r"\b(method(?:s|ology)|materials?\s+and\s+methods?)\b",
        "results": r"\b(results?|findings?)\b",
        "discussion": r"\b(discussion)\b",
        "conclusion": r"\b(conclusion(?:s)?|summary)\b",
        "references": r"\b(references?|bibliography)\b",
    }

    lines = text.split("\n")
    sections: dict[str, list[str]] = {k: [] for k in section_patterns}
    current_section: str | None = None

    for line in lines:
        line_lower = line.lower().strip()
        matched = False
        for section, pattern in section_patterns.items():
            if re.match(pattern, line_lower, re.IGNORECASE) and len(line_lower) < 80:
                current_section = section
                matched = True
                break
        if not matched and current_section:
            sections[current_section].append(line)

    return {k: "\n".join(v).strip()[:8000] for k, v in sections.items()}


def _save_manuscript_sections(
    db,
    manuscript_uuid: uuid_module.UUID,
    sections: dict[str, str],
    file_id: uuid_module.UUID | None = None,
) -> None:
    """Persist extracted sections to manuscript_sections table, per file:
    a review copy's sections never mix with the original's (leak path 6)."""
    from app.models.manuscript_section import ManuscriptSection

    # Delete existing sections of this file (idempotent re-run)
    db.query(ManuscriptSection).filter(
        ManuscriptSection.manuscript_id == manuscript_uuid,
        ManuscriptSection.file_id == file_id
        if file_id
        else ManuscriptSection.file_id.is_(None),
    ).delete()

    section_order = [
        "abstract",
        "introduction",
        "methodology",
        "results",
        "discussion",
        "conclusion",
        "references",
    ]
    for section_type in section_order:
        text = sections.get(section_type, "").strip()
        if text:
            words = len(text.split())
            db.add(
                ManuscriptSection(
                    manuscript_id=manuscript_uuid,
                    file_id=file_id,
                    type=section_type,
                    text=text,
                    word_count=words,
                    detection_confidence=0.8,  # heuristic; Phase 3 will use LLM classifier
                )
            )

    db.commit()
    logger.info(f"Saved {len(section_order)} sections for manuscript {manuscript_uuid}")


# ---------------------------------------------------------------------------
# AI Review System Prompt
# ---------------------------------------------------------------------------

# The text is the released prompt template 'review.system' (app/ai_gateway/prompts/).
REVIEW_SYSTEM_PROMPT = get_prompt("review.system").text


# ---------------------------------------------------------------------------
# AI Client Factory
# ---------------------------------------------------------------------------


def _get_ai_response(
    prompt: str,
    provider: str,
    model: str,
    api_key: str,
    base_url: str | None = None,
    system_prompt: str = REVIEW_SYSTEM_PROMPT,
) -> tuple[str, int, int]:
    """
    Call the AI provider through the gateway and return (response_text,
    input_tokens, output_tokens). Kept for one release so the agents and
    tasks are unchanged (SPEC-ai-gateway R8); the caller sets the gateway
    context. Tokens the provider didn't report come back as 0, as before.
    """
    from app.ai_gateway import gateway
    from app.ai_gateway.prompts import find_released
    from app.ai_gateway.providers import ChatRequest
    from app.models.ai_run import KeySource

    template = find_released(system_prompt)
    # On a journal's manuscript the gateway takes the journal's key itself.
    journal = gateway.current().journal_id is not None
    result = gateway.run(
        ChatRequest(
            model=model,
            system_prompt=system_prompt,
            prompt=prompt,
            template_id=template.id if template else None,
        ),
        key=None
        if journal
        else gateway.Key(provider, model, api_key, base_url, KeySource.USER),
        template=template,
    )
    return result.text, result.tokens_in or 0, result.tokens_out or 0


def owner_gateway_fields(
    owner_id: uuid_module.UUID,
    manuscript_id: uuid_module.UUID,
    journal_id: uuid_module.UUID | None,
    personal: str,
    journal: str,
) -> dict[str, Any]:
    """The gateway context of work the manuscript's owner starts: `personal`
    in personal mode, `journal` on the journal's policy and key otherwise."""
    return {
        "assistant": journal if journal_id else personal,
        "audience": Audience.AUTHOR if journal_id else Audience.OWNER,
        "requester_type": ActorType.USER,
        "requester_id": owner_id,
        "manuscript_id": manuscript_id,
        "journal_id": journal_id,
    }


def _journal_of(db, manuscript_id: uuid_module.UUID) -> uuid_module.UUID | None:
    from app.models.manuscript import Manuscript

    manuscript = db.get(Manuscript, manuscript_id)
    return manuscript.journal_id if manuscript else None


def _default_model(provider: str) -> str:
    from app.ai_gateway.keys import default_model

    return default_model(provider)


# ---------------------------------------------------------------------------
# Store review comments to DB
# ---------------------------------------------------------------------------


def _store_review_comments(
    db,
    manuscript_uuid: uuid_module.UUID,
    job_uuid: uuid_module.UUID,
    agent_results: list,
    assignment_id: uuid_module.UUID | None = None,
) -> None:
    """Persist all agent comments as ReviewComment rows."""
    from app.models.review_comment import ReviewComment as ReviewCommentModel

    # Delete existing comments for this job (idempotent re-run)
    db.query(ReviewCommentModel).filter(ReviewCommentModel.job_id == job_uuid).delete()

    for agent_result in agent_results:
        for comment in agent_result.comments:
            db.add(
                ReviewCommentModel(
                    manuscript_id=manuscript_uuid,
                    assignment_id=assignment_id,
                    # New columns
                    job_id=job_uuid,
                    agent_name=agent_result.agent_name,
                    comment_type=comment.comment_type,
                    section=comment.section,
                    content=comment.content,
                    evidence_quote=comment.evidence_quote,
                    is_actionable=comment.actionable,
                    # Original columns
                    agent_source=agent_result.agent_name,
                    comment_text=comment.content or "",
                    evidence_quotation=comment.evidence_quote,
                    severity=comment.severity,
                    status="pending",
                )
            )
    db.commit()


# ---------------------------------------------------------------------------
# Multi-agent orchestrator
# ---------------------------------------------------------------------------

VALID_RECOMMENDATIONS = ("accept", "minor_revision", "major_revision", "reject")


class ReviewIncompleteError(RuntimeError):
    """The agents did not produce a usable review; the job must not succeed."""


def _check_review_outcome(specialist_results: list, meta_result) -> str:
    """
    Decide whether a multi-agent run produced a usable review.

    Returns the meta-reviewer's validated recommendation. Raises
    ReviewIncompleteError if the meta-reviewer failed or returned no valid
    recommendation, or if a majority of the specialist agents failed.
    A minority of failed specialists is tolerated and recorded in `_agents`.
    """
    failed = [r for r in specialist_results if r.error]
    if len(failed) * 2 > len(specialist_results):
        details = "; ".join(f"{r.agent_name}: {r.error}" for r in failed)
        raise ReviewIncompleteError(
            f"{len(failed)} of {len(specialist_results)} review agents failed ({details})"
        )
    if meta_result.error:
        raise ReviewIncompleteError(f"Meta-reviewer failed: {meta_result.error}")

    recommendation = meta_result.raw_output.get("recommendation")
    if recommendation not in VALID_RECOMMENDATIONS:
        raise ReviewIncompleteError(
            f"Meta-reviewer returned no valid recommendation (got {recommendation!r})"
        )
    return recommendation


def _run_multi_agent_review(
    job_id: str,
    manuscript_uuid: uuid_module.UUID,
    sections: dict[str, str],
    provider: str,
    model: str,
    api_key: str,
    base_url: str | None,
    owner_id: str,
    db,
    guideline_text: str | None = None,
) -> dict[str, Any]:
    """
    Orchestrate all 5 specialized agents + meta-reviewer.
    Publishes SSE events to Redis after each agent completes.

    Returns the final synthesized result dict.
    """
    from app.services.rag_retrieval import (
        format_agent_summaries_for_meta,
        retrieve_context,
    )
    from app.services.review_agents.agents import (
        ComplianceAgent,
        DomainExpertAgent,
        MetaReviewerAgent,
        MethodologyAgent,
        ScopeAgent,
        WritingAgent,
    )

    full_text = sections.get("full_text", "")

    agent_classes = [
        ScopeAgent,
        MethodologyAgent,
        WritingAgent,
        ComplianceAgent,
        DomainExpertAgent,
    ]

    completed_results = []
    total_agents = len(agent_classes) + 1  # +1 for meta

    _publish_event(
        job_id,
        "review_started",
        {
            "total_agents": total_agents,
            "manuscript_id": str(manuscript_uuid),
        },
    )

    for idx, AgentClass in enumerate(agent_classes):
        agent = AgentClass(
            provider=provider,
            model=model,
            api_key=api_key,
            base_url=base_url,
        )

        _publish_event(
            job_id,
            "agent_started",
            {
                "agent": agent.name,
                "agent_role": agent.role,
                "step": idx + 1,
                "total": total_agents,
            },
        )

        # Retrieve RAG context for this agent. Not on a journal's manuscript:
        # the knowledge base is the owner's personal one.
        rag_context = ""
        try:
            if gateway.current().journal_id is None:
                rag_context = retrieve_context(
                    db=db,
                    owner_id=owner_id,
                    query=f"{agent.role}: {sections.get('abstract', '')[:300]}",
                    provider=provider,
                    model=model,
                    api_key=api_key,
                    base_url=base_url,
                )
        except Exception as e:
            logger.warning(f"[{job_id}] RAG retrieval failed for {agent.name}: {e}")

        # Run agent
        result = agent.run(
            sections=sections,
            rag_context=rag_context or None,
            full_text=full_text,
            validate_evidence=True,
        )

        completed_results.append(result)

        # Publish agent completion event
        _publish_event(
            job_id,
            "agent_completed",
            {
                "agent": result.agent_name,
                "agent_role": result.agent_role,
                "step": idx + 1,
                "total": total_agents,
                "summary": result.summary[:300],
                "score": result.score,
                "comment_count": len(result.comments),
                "error": result.error,
                "grounding_score": (
                    result.validation_report.grounding_score
                    if result.validation_report
                    else None
                ),
            },
        )

    # Meta-reviewer synthesis
    _publish_event(
        job_id,
        "agent_started",
        {
            "agent": "meta_reviewer_agent",
            "agent_role": "Meta-Reviewer (Editorial Decision)",
            "step": total_agents,
            "total": total_agents,
        },
    )

    meta_agent = MetaReviewerAgent(
        provider=provider,
        model=model,
        api_key=api_key,
        base_url=base_url,
    )
    agent_summaries = format_agent_summaries_for_meta(completed_results)
    # Inject guideline text into summaries if provided
    if guideline_text:
        agent_summaries = (
            f"## Journal Guidelines\n{guideline_text[:1000]}\n\n" + agent_summaries
        )

    meta_result = meta_agent.run(
        sections=sections,
        rag_context=agent_summaries,
        full_text=full_text,
        validate_evidence=False,  # Meta-reviewer works on summaries, not raw text
    )
    specialist_results = list(completed_results)
    completed_results.append(meta_result)

    _publish_event(
        job_id,
        "agent_completed",
        {
            "agent": meta_result.agent_name,
            "agent_role": meta_result.agent_role,
            "step": total_agents,
            "total": total_agents,
            "summary": meta_result.summary[:300],
            "score": meta_result.score,
            "recommendation": meta_result.raw_output.get("recommendation"),
            "error": meta_result.error,
        },
    )

    # Never store a fabricated decision: raise so the job is marked FAILED
    recommendation = _check_review_outcome(specialist_results, meta_result)

    # Build final result dict (compatible with legacy format + new fields)
    meta_raw = meta_result.raw_output
    final_result = {
        # Legacy fields (preserve backward compat with existing AIJob.result consumers)
        "title": sections.get("title", meta_raw.get("title", "")),
        "summary": {
            "objective_methodology_findings": meta_result.summary,
            "main_contribution": meta_raw.get("recommendation_justification", ""),
        },
        "recommendation": recommendation,
        "recommendation_justification": meta_raw.get(
            "recommendation_justification", ""
        ),
        "required_revisions": meta_raw.get("required_revisions", []),
        "major_comments": [
            c.content for c in meta_result.comments if c.comment_type == "major"
        ],
        "minor_comments": [
            c.content for c in meta_result.comments if c.comment_type == "minor"
        ],
        "scores": meta_raw.get("scores", {}),
        # New multi-agent fields
        "_multi_agent": True,
        "_agents": [
            {
                "name": r.agent_name,
                "role": r.agent_role,
                "summary": r.summary,
                "score": r.score,
                "comment_count": len(r.comments),
                "grounding_score": (
                    r.validation_report.grounding_score if r.validation_report else None
                ),
                "error": r.error,
            }
            for r in completed_results
        ],
    }

    return final_result, completed_results


# ---------------------------------------------------------------------------
# Main Celery Task
# ---------------------------------------------------------------------------


@celery_app.task(
    name="app.workers.ai_tasks.run_full_review",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    acks_late=True,
)
def run_full_review(
    self,
    job_id: str,
    manuscript_id: str,
    file_path: str,
    provider: str | None,
    model: str | None,
    guideline_text: str | None,
    owner_id: str,
    assignment_id: str | None = None,
    input_file_id: str | None = None,
) -> dict[str, Any]:
    """
    Full AI peer review pipeline (multi-agent).

    Steps:
    1. Get the key, after the policy check (the journal's, or BYOK)
    2. Download PDF/DOCX from S3
    3. Extract text + parse + save sections to DB
    4. Run multi-agent review pipeline (Scope → Methodology → Writing → Compliance → Domain → Meta)
    5. Store ReviewComments + update AIJob + manuscript status

    With `assignment_id`, it is a reviewer's review assistant (SPEC-peer-review
    AI): audience REVIEWER, the reviewer as requester, `input_file_id` (the
    round's review copy) as the only input, comments on the assignment, and
    the manuscript itself left untouched.
    """
    from app.models.ai_job import AIJobStatus
    from app.models.manuscript import ManuscriptStatus
    from app.services.storage_service import StorageService

    db = _get_sync_session()
    job_uuid = uuid_module.UUID(job_id)
    manuscript_uuid = uuid_module.UUID(manuscript_id)
    file_uuid = uuid_module.UUID(input_file_id) if input_file_id else None
    reviewer_run = assignment_id is not None

    gateway_token = None
    try:
        # Mark job as running
        from app.models.ai_job import AIJob

        job = db.get(AIJob, job_uuid)
        if job is None:
            logger.error(f"AI job {job_id} not found")
            return {"error": "Job not found"}

        job.status = AIJobStatus.RUNNING
        db.commit()

        # Every AI call of this job goes through the gateway on the
        # requester's behalf (SPEC-ai-gateway R1), recorded against the job.
        journal_id = _journal_of(db, manuscript_uuid)
        if reviewer_run:
            from app.peer_review.assistant import gateway_fields_sync

            fields = gateway_fields_sync(db, uuid_module.UUID(assignment_id), file_uuid)
        else:
            fields = owner_gateway_fields(
                uuid_module.UUID(owner_id),
                manuscript_uuid,
                journal_id,
                personal="PERSONAL_REVIEW",
                journal="REVIEW_ASSISTANT",
            )
        gateway_token = gateway.enter(job_id=job_uuid, **fields)

        # Step 1: the key, after the policy check (the journal's, or BYOK).
        # First, so a refused run reads no file.
        key = gateway.resolve_key(provider)
        resolved_provider, resolved_model = key.provider, key.model
        api_key, base_url = key.api_key, key.base_url
        if model and journal_id is None:
            resolved_model = model

        # Step 2: Download file
        logger.info(f"[{job_id}] Downloading file: {file_path}")
        storage = StorageService()
        file_bytes = storage.download_to_bytes(file_path)

        # Step 3: Extract text + save sections
        logger.info(f"[{job_id}] Extracting text ({len(file_bytes)} bytes)")
        sections = _extract_text_for_file(file_bytes, file_path)
        _save_manuscript_sections(db, manuscript_uuid, sections, file_uuid)

        logger.info(
            f"[{job_id}] Starting multi-agent review via {resolved_provider}/{resolved_model}"
        )

        # Step 4: Run multi-agent pipeline
        result, agent_results = _run_multi_agent_review(
            job_id=job_id,
            manuscript_uuid=manuscript_uuid,
            sections=sections,
            provider=resolved_provider,
            model=resolved_model,
            api_key=api_key,
            base_url=base_url,
            owner_id=owner_id,
            db=db,
            guideline_text=guideline_text,
        )

        # Add provider metadata
        result["_provider"] = resolved_provider
        result["_model"] = resolved_model

        # Step 5: Store comments
        _store_review_comments(
            db,
            manuscript_uuid,
            job_uuid,
            agent_results,
            uuid_module.UUID(assignment_id) if reviewer_run else None,
        )

        # Step 6: Update DB
        job.status = AIJobStatus.SUCCESS
        job.result = result
        job.provider = resolved_provider
        job.model = resolved_model

        from app.models.manuscript import Manuscript

        # A reviewer's drafts never change the manuscript
        manuscript = None if reviewer_run else db.get(Manuscript, manuscript_uuid)
        if manuscript:
            if not manuscript.title and result.get("title"):
                manuscript.title = result["title"][:500]
            manuscript.status = ManuscriptStatus.REVIEWED

        db.commit()

        _publish_event(
            job_id,
            "review_complete",
            {
                "recommendation": result.get("recommendation"),
                "overall_score": result.get("scores", {}).get("overall"),
            },
        )

        logger.info(f"[{job_id}] Review complete: {result.get('recommendation')}")
        return result

    except Exception as exc:
        logger.exception(f"[{job_id}] Review failed: {exc}")

        _publish_event(job_id, "review_failed", {"error": str(exc)[:500]})

        try:
            from app.models.ai_job import AIJob
            from app.models.manuscript import Manuscript

            job = db.get(AIJob, job_uuid)
            if job:
                job.status = AIJobStatus.FAILED
                job.error_message = str(exc)[:2000]

            manuscript = None if reviewer_run else db.get(Manuscript, manuscript_uuid)
            if manuscript:
                manuscript.status = ManuscriptStatus.FAILED

            db.commit()
        except Exception as db_exc:
            logger.exception(f"[{job_id}] Failed to update error state: {db_exc}")

        # A refusal won't change on retry (and each retry would be another row).
        refused = isinstance(exc, gateway.AIPolicyRefused)
        if not refused and self.request.retries < self.max_retries:
            raise self.retry(exc=exc)

        return {"error": str(exc)}
    finally:
        if gateway_token is not None:
            gateway.leave(gateway_token)
        db.close()


# ---------------------------------------------------------------------------
# Metadata Extraction Task
# ---------------------------------------------------------------------------

# The text is the released prompt template 'metadata.system' (app/ai_gateway/prompts/).
# Personal mode keeps v1 (writes the Phase 0 columns); a journal draft gets
# v2's contributors and references as suggestions (SPEC-submissions, AI).
METADATA_SYSTEM_PROMPT = get_prompt("metadata.system", 1).text
JOURNAL_METADATA_PROMPT = get_prompt("metadata.system", 2).text


@celery_app.task(
    name="app.workers.ai_tasks.extract_metadata",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    acks_late=True,
)
def extract_metadata(
    self,
    job_id: str,
    manuscript_id: str,
    file_path: str,
    provider: str | None,
    model: str | None,
    owner_id: str,
    input_file_id: str | None = None,
    version_id: str | None = None,
) -> dict[str, Any]:
    """
    Extract metadata from the manuscript file. Personal mode: write it to the
    manuscript (Phase 0). A journal draft: write nothing; the run's output in
    the ledger is the author's suggestion (SPEC-submissions, AI principle 1).
    """
    import json

    from app.models.ai_job import AIJobStatus
    from app.services.storage_service import StorageService

    db = _get_sync_session()
    job_uuid = uuid_module.UUID(job_id)
    manuscript_uuid = uuid_module.UUID(manuscript_id)

    gateway_token = None
    try:
        from app.models.ai_job import AIJob

        job = db.get(AIJob, job_uuid)
        if job is None:
            return {"error": "Job not found"}

        job.status = AIJobStatus.RUNNING
        db.commit()

        # Every AI call of this job goes through the gateway on the owner's
        # behalf (SPEC-ai-gateway R1), and is recorded against the job.
        journal_id = _journal_of(db, manuscript_uuid)
        gateway_token = gateway.enter(
            job_id=job_uuid,
            **owner_gateway_fields(
                uuid_module.UUID(owner_id),
                manuscript_uuid,
                journal_id,
                personal="METADATA_EXTRACTION",
                journal="METADATA_EXTRACTION",
            ),
            version_id=uuid_module.UUID(version_id) if version_id else None,
            input_file_id=uuid_module.UUID(input_file_id) if input_file_id else None,
        )

        storage = StorageService()
        file_bytes = storage.download_to_bytes(file_path)

        sections = _extract_text_for_file(file_bytes, file_path)
        first_pages = sections.get("full_text", "")[:15000]

        key = gateway.resolve_key(provider)
        resolved_provider, resolved_model = key.provider, key.model
        api_key, base_url = key.api_key, key.base_url
        if model and journal_id is None:
            resolved_model = model

        prompt = (
            f"Extract metadata from the following manuscript text:\n\n{first_pages}"
        )

        response_text, input_tokens, output_tokens = _get_ai_response(
            prompt=prompt,
            provider=resolved_provider,
            model=resolved_model,
            api_key=api_key,
            base_url=base_url,
            system_prompt=JOURNAL_METADATA_PROMPT
            if journal_id
            else METADATA_SYSTEM_PROMPT,
        )

        try:
            # Clean response text just in case there are markdown blocks
            clean_text = response_text.strip()
            if clean_text.startswith("```json"):
                clean_text = clean_text[7:]
            if clean_text.startswith("```"):
                clean_text = clean_text[3:]
            if clean_text.endswith("```"):
                clean_text = clean_text[:-3]

            result = json.loads(clean_text)
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse LLM JSON: {e}")
            result = {"title": None, "abstract": None, "keywords": [], "authors": []}

        # Update Manuscript record
        from app.models.manuscript import Manuscript

        manuscript = db.get(Manuscript, manuscript_uuid)
        if manuscript and journal_id is None:
            manuscript.title = result.get("title")
            manuscript.abstract = result.get("abstract")
            manuscript.keywords = result.get("keywords")
            manuscript.authors = result.get("authors")

        # Update Job record
        job.status = AIJobStatus.SUCCESS
        job.result = result
        job.provider = resolved_provider
        job.model = resolved_model
        job.cost_tokens_input = input_tokens
        job.cost_tokens_output = output_tokens

        db.commit()

        _publish_event(job_id, "metadata_extracted", result)

        return result

    except Exception as exc:
        logger.exception(f"[{job_id}] Metadata extraction failed: {exc}")

        _publish_event(job_id, "metadata_extraction_failed", {"error": str(exc)[:500]})

        try:
            from app.models.ai_job import AIJob

            job = db.get(AIJob, job_uuid)
            if job:
                job.status = AIJobStatus.FAILED
                job.error_message = str(exc)[:2000]
            db.commit()
        except Exception:
            pass

        # A refusal won't change on retry (and each retry would be another row).
        refused = isinstance(exc, gateway.AIPolicyRefused)
        if not refused and self.request.retries < self.max_retries:
            raise self.retry(exc=exc)

        return {"error": str(exc)}
    finally:
        if gateway_token is not None:
            gateway.leave(gateway_token)
        db.close()
