"""
Metadata extraction: title, abstract, keywords and authors from the file.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.ai_gateway import gateway
from app.ai_gateway.keys import Key
from app.ai_gateway.prompts import Prompt, get_prompt
from app.ai_gateway.providers import ChatResult
from app.ai_review import progress, text
from app.ai_review.ask import ask
from app.ai_review.jobs import owner_gateway_fields, resolve_key, run_job
from app.models.ai_job import AIJob, AIJobStatus
from app.models.manuscript import Manuscript
from app.services.storage_service import StorageService

# Personal mode keeps v1 (writes the Phase 0 columns); a journal draft gets
# v2's contributors and references as suggestions (SPEC-submissions, AI).
PERSONAL_PROMPT = get_prompt("metadata.system", 1)
JOURNAL_PROMPT = get_prompt("metadata.system", 2)


def extract(key: Key, template: Prompt, manuscript_text: str) -> ChatResult:
    prompt = (
        f"Extract metadata from the following manuscript text:\n\n{manuscript_text}"
    )
    return ask(key, template, prompt)


def run_extraction(
    job_id: str,
    manuscript_id: str,
    file_path: str,
    provider: str | None,
    model: str | None,
    owner_id: str,
    input_file_id: str | None = None,
    version_id: str | None = None,
    *,
    last_try: bool,
) -> dict[str, Any]:
    """
    Extract metadata from the manuscript file. Personal mode: write it to the
    manuscript (Phase 0). A journal draft: write nothing; the run's output in
    the ledger is the author's suggestion (SPEC-submissions, AI principle 1).
    """
    manuscript_uuid = uuid.UUID(manuscript_id)

    def work(db: Session, job: AIJob) -> dict[str, Any]:
        manuscript = db.get(Manuscript, manuscript_uuid)
        journal_id = manuscript.journal_id if manuscript else None
        # Every AI call of this job goes through the gateway on the owner's
        # behalf (SPEC-ai-gateway R1), and is recorded against the job.
        with gateway.context(
            job_id=job.id,
            **owner_gateway_fields(
                uuid.UUID(owner_id),
                manuscript_uuid,
                journal_id,
                personal="METADATA_EXTRACTION",
                journal="METADATA_EXTRACTION",
            ),
            version_id=uuid.UUID(version_id) if version_id else None,
            input_file_id=uuid.UUID(input_file_id) if input_file_id else None,
        ):
            data = StorageService().download_to_bytes(file_path)
            sections = text.extract_text(data, file_path)
            key = resolve_key(provider, model)
            answer = extract(
                key,
                JOURNAL_PROMPT if journal_id else PERSONAL_PROMPT,
                sections.get("full_text", "")[:15000],
            )
        result = _parse(answer.text)

        if manuscript and journal_id is None:
            for field in ("title", "abstract", "keywords", "authors"):
                if result.get(field):  # nothing found: keep what's there
                    setattr(manuscript, field, result[field])

        job.status = AIJobStatus.SUCCESS
        job.result = result
        job.provider = key.provider
        job.model = key.model
        job.cost_tokens_input = answer.tokens_in or 0
        job.cost_tokens_output = answer.tokens_out or 0
        db.commit()

        progress.publish(job_id, "metadata_extracted", result)
        return result

    return run_job(
        job_id, work, last_try=last_try, failed_event="metadata_extraction_failed"
    )


def _parse(answer: str) -> dict[str, Any]:
    # Clean response text just in case there are markdown blocks
    clean_text = answer.strip()
    if clean_text.startswith("```json"):
        clean_text = clean_text[7:]
    if clean_text.startswith("```"):
        clean_text = clean_text[3:]
    if clean_text.endswith("```"):
        clean_text = clean_text[:-3]
    return json.loads(clean_text)
