"""
AI abstract translation (SPEC-publishing AI section; submissions M2 delta 1;
m2-domain-model decision 9; task PB8).

A person asks for one of the journal's other languages; the title, abstract
and keywords in the primary language go to the model through the gateway
(audience STAFF on an article, AUTHOR in the submitter's draft), and the
answer is saved as a machine-translated text with its run. It is never
public, and never submitted, until a person approves it; approving records
the run's disposition: KEPT when the text is still what the model wrote,
EDITED otherwise. Translating the same language again discards the earlier
run. With AI off, or a journal that doesn't allow the assistant, the gateway
refuses (AIPolicyRefused, a 403) and nothing changes.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.ai_gateway import gateway
from app.ai_gateway.ledger import record_disposition
from app.ai_gateway.prompts import get_prompt
from app.ai_gateway.providers import ChatRequest
from app.journal_setup.catalog import LANGUAGES
from app.journal_setup.service import get_journal_settings
from app.models.ai_run import AIRun, AIRunStatus, Audience, Disposition
from app.models.domain_event import ActorType
from app.models.manuscript_text import ManuscriptText
from app.models.publishing import Article, ArticleText
from app.models.user import User
from app.publishing import service
from app.submissions import service as submissions
from app.submissions.service import problem

ASSISTANT = "ABSTRACT_TRANSLATION"
TEMPLATE_ID = "abstract_translation.system"
_NAMES = {lang.tag: lang.name for lang in LANGUAGES}
_SPACE = re.compile(r"\s+")


class UnreadableAnswerError(ValueError):
    """The model's answer isn't the JSON object the prompt asks for."""


# ── Pure parts ────────────────────────────────────────────────────────────


def build_prompt(
    source: dict[str, Any], source_language: str, target_language: str
) -> str:
    keywords = "\n".join(f"- {k}" for k in source.get("keywords") or []) or "(none)"
    return (
        f"Source language: {_NAMES.get(source_language, source_language)}"
        f" ({source_language})\n"
        f"Target language: {_NAMES.get(target_language, target_language)}"
        f" ({target_language})\n\n"
        f"Title:\n{source.get('title') or ''}\n\n"
        f"Abstract:\n{source.get('abstract') or ''}\n\n"
        f"Keywords:\n{keywords}"
    )


def parse_answer(text: str) -> dict[str, Any]:
    """The JSON object in the answer, fences and preamble allowed around it."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise UnreadableAnswerError("no JSON object in the answer")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise UnreadableAnswerError("the answer isn't valid JSON") from exc
    title, abstract = data.get("title"), data.get("abstract")
    keywords = data.get("keywords", [])
    if (
        not isinstance(title, str | None)
        or not isinstance(abstract, str | None)
        or not isinstance(keywords, list)
        or not all(isinstance(k, str) for k in keywords)
        or not (title or abstract)
    ):
        raise UnreadableAnswerError("the answer doesn't have the expected fields")
    return {"title": title, "abstract": abstract, "keywords": keywords}


def _normal(value: Any) -> str:
    return _SPACE.sub(" ", json.dumps(value, ensure_ascii=False)).strip()


def disposition_of(drafted: dict[str, Any], kept: dict[str, Any]) -> Disposition:
    same = all(_normal(drafted.get(k)) == _normal(kept.get(k)) for k in drafted)
    return Disposition.KEPT if same else Disposition.EDITED


# ── The call ──────────────────────────────────────────────────────────────


def _call(fields: dict[str, Any], prompt: str) -> str:
    template = get_prompt(TEMPLATE_ID)
    with gateway.context(**fields):
        return gateway.run(
            ChatRequest(
                model="",  # the journal's configured model
                system_prompt=template.text,
                prompt=prompt,
                template_id=template.id,
            ),
            template=template,
        ).text


async def _latest_run(db: AsyncSession, journal_id: uuid.UUID, user: User) -> AIRun:
    """The run just made: the gateway records it on its own session."""
    return await db.scalar(
        select(AIRun)
        .where(
            AIRun.journal_id == journal_id,
            AIRun.assistant == ASSISTANT,
            AIRun.requester_id == user.id,
            AIRun.status == AIRunStatus.SUCCEEDED,
        )
        .order_by(AIRun.created_at.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )


def _check_language(language: str, primary: str | None, others: list[str]) -> None:
    if language == primary or language not in others:
        raise problem(
            422,
            "validation",
            "Invalid Language",
            "Pick one of the journal's other languages",
            {"language": "Pick one of the journal's other languages"},
        )


def _source(texts: dict[str, Any], primary: str | None) -> dict[str, Any]:
    row = texts.get(primary)
    if row is None or not ((row.title or "").strip() or (row.abstract or "").strip()):
        raise problem(
            422,
            "nothing-to-translate",
            "Nothing To Translate",
            "Enter the title and abstract in the journal's primary language first",
        )
    return {
        "title": row.title,
        "abstract": row.abstract,
        "keywords": list(row.keywords or []),
    }


async def _translate(
    db: AsyncSession,
    fields: dict[str, Any],
    source: dict[str, Any],
    source_language: str,
    target_language: str,
    user: User,
) -> tuple[dict[str, Any], AIRun]:
    # Release the row locks while the model writes; the caller checks again
    await db.commit()
    answer = await run_in_threadpool(
        _call, fields, build_prompt(source, source_language, target_language)
    )
    run = await _latest_run(db, fields["journal_id"], user)
    try:
        return parse_answer(answer), run
    except UnreadableAnswerError as exc:
        if run is not None:
            await record_disposition(db, run.id, Disposition.DISCARDED, by=user.id)
            await db.commit()
        raise problem(
            502,
            "unreadable-translation",
            "Unreadable Translation",
            "The model's answer couldn't be read; try again",
        ) from exc


async def _replace(
    db: AsyncSession, row: Any, values: dict[str, Any], run: AIRun, user: User
) -> None:
    if row.ai_run_id is not None and row.ai_run_id != run.id:
        await record_disposition(db, row.ai_run_id, Disposition.DISCARDED, by=user.id)
    row.title, row.abstract = values["title"], values["abstract"]
    row.keywords = values["keywords"]
    row.machine_translated, row.ai_run_id = True, run.id
    row.approved_by = row.approved_at = None


async def _approve(db: AsyncSession, row: Any, user: User) -> None:
    if row is None or not row.machine_translated or row.approved_at is not None:
        raise problem(
            409,
            "nothing-to-approve",
            "Nothing To Approve",
            "Only a machine-translated text waiting for approval can be approved",
        )
    row.approved_by, row.approved_at = user.id, datetime.now(UTC)
    if row.ai_run_id is not None:
        run = await db.get(AIRun, row.ai_run_id)
        try:
            drafted = parse_answer(run.output or "")
        except UnreadableAnswerError:
            drafted = {}
        kept = {
            "title": row.title,
            "abstract": row.abstract,
            "keywords": list(row.keywords or []),
        }
        await record_disposition(db, run.id, disposition_of(drafted, kept), by=user.id)


def _not_found() -> HTTPException:
    return problem(404, "not-found", "Not Found", "No such text")


# ── Staff, on an article ──────────────────────────────────────────────────


async def _article_texts(db: AsyncSession, article: Article) -> dict[str, ArticleText]:
    found = await db.execute(
        select(ArticleText).where(ArticleText.article_id == article.id)
    )
    return {t.language: t for t in found.scalars()}


async def translate_article(
    db: AsyncSession, article_id: uuid.UUID, user: User, language: str
) -> ArticleText:
    article = await service.get_article(db, article_id, user)
    settings = await get_journal_settings(db, article.journal_id)
    _check_language(language, settings.primary_language, list(settings.other_languages))
    source = _source(await _article_texts(db, article), settings.primary_language)
    fields = {
        "assistant": ASSISTANT,
        "audience": Audience.STAFF,
        "requester_type": ActorType.USER,
        "requester_id": user.id,
        "journal_id": article.journal_id,
        "manuscript_id": article.manuscript_id,
    }
    values, run = await _translate(
        db, fields, source, settings.primary_language, language, user
    )

    article = await service.get_article(db, article_id, user)
    row = (await _article_texts(db, article)).get(language)
    if row is None:
        row = ArticleText(article_id=article.id, language=language)
        db.add(row)
    await _replace(db, row, values, run, user)
    service._touch(article)
    service._emit_updated(db, article, user, ["texts"])
    await db.commit()
    await db.refresh(row)
    return row


async def approve_article_text(
    db: AsyncSession, article_id: uuid.UUID, user: User, language: str
) -> ArticleText:
    article = await service.get_article(db, article_id, user)
    row = (await _article_texts(db, article)).get(language)
    await _approve(db, row, user)
    service._touch(article)
    service._emit_updated(db, article, user, ["texts"])
    await db.commit()
    await db.refresh(row)
    return row


# ── The author, in their draft ────────────────────────────────────────────


async def _draft_texts(
    db: AsyncSession, manuscript_id: uuid.UUID
) -> dict[str, ManuscriptText]:
    found = await db.execute(
        select(ManuscriptText).where(ManuscriptText.manuscript_id == manuscript_id)
    )
    return {t.language: t for t in found.scalars()}


async def translate_draft(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, language: str
) -> ManuscriptText:
    m, version, settings = await submissions.editable(db, manuscript_id, user)
    _check_language(language, settings.primary_language, list(settings.other_languages))
    source = _source(await _draft_texts(db, m.id), settings.primary_language)
    fields = {
        "assistant": ASSISTANT,
        "audience": Audience.AUTHOR,
        "requester_type": ActorType.USER,
        "requester_id": user.id,
        "journal_id": m.journal_id,
        "manuscript_id": m.id,
        "version_id": version.id,
    }
    values, run = await _translate(
        db, fields, source, settings.primary_language, language, user
    )

    m, _, _ = await submissions.editable(db, manuscript_id, user)
    row = (await _draft_texts(db, m.id)).get(language)
    if row is None:
        row = ManuscriptText(id=uuid.uuid4(), manuscript_id=m.id, language=language)
        db.add(row)
    await _replace(db, row, values, run, user)
    submissions._touch(m)
    await db.commit()
    await db.refresh(row)
    return row


async def approve_draft_text(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, language: str
) -> ManuscriptText:
    m, _, _ = await submissions.editable(db, manuscript_id, user)
    row = (await _draft_texts(db, m.id)).get(language)
    if row is None:
        raise _not_found()
    await _approve(db, row, user)
    submissions._touch(m)
    await db.commit()
    await db.refresh(row)
    return row
