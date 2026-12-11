"""
AI reference structuring (SPEC-publishing AI section, decision 3; task PB9).

The editor asks for drafts: the article's reference strings, numbered, go to
the model through the gateway (audience STAFF), and the answer comes back as
one draft per reference (authors, title, container, year, volume, issue,
pages, DOI). Nothing is stored. The editor then sends the drafts they accept,
edited or not; only those are written to `article_references.structured`
and `.doi`, and the run's disposition records what became of the draft:
KEPT (every draft accepted unchanged), EDITED (some accepted, or changed),
DISCARDED (none). A run is decided once.

A DOI in a draft is kept only when it is written in the reference string
itself: the model may not supply one (the prompt forbids it, and this
checks it). `indexing` uses accepted structures in Crossref and JATS.

A run is tied to its article only loosely (same journal, requester,
assistant and manuscript, not yet decided): the ledger has no article id,
and an editor who could misapply a run could type the same structure
through the edit route anyway. Recorded in tasks/publishing PB9.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.ai_gateway import gateway
from app.ai_gateway.ledger import record_disposition
from app.ai_gateway.prompts import get_prompt
from app.ai_gateway.providers import ChatRequest
from app.models.ai_run import AIRun, AIRunStatus, Audience, Disposition
from app.models.domain_event import ActorType
from app.models.publishing import ArticleReference
from app.models.user import User
from app.publishing import service
from app.submissions.service import problem

ASSISTANT = "REFERENCE_STRUCTURING"
TEMPLATE_ID = "reference_structuring.system"
FIELDS = ("authors", "title", "container", "year", "volume", "issue", "pages")
_DOI = re.compile(r"^10\.\d{4,9}/\S+$")


class UnreadableAnswerError(ValueError):
    """The model's answer isn't the JSON object the prompt asks for."""


# ── Pure parts ────────────────────────────────────────────────────────────


def build_prompt(references: list[str]) -> str:
    return "References:\n" + "\n".join(f"{n}. {r}" for n, r in enumerate(references, 1))


def _text(value: Any) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def _structure(entry: dict[str, Any]) -> dict[str, Any]:
    authors = entry.get("authors") or []
    return {
        "authors": [a.strip() for a in authors if isinstance(a, str) and a.strip()]
        if isinstance(authors, list)
        else [],
        **{k: _text(entry.get(k)) for k in FIELDS if k != "authors"},
    }


def _doi_in(doi: Any, raw: str) -> str | None:
    """The DOI, when it is well formed and written in the reference itself."""
    doi = _text(doi)
    if doi is None:
        return None
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi, flags=re.I)
    if not _DOI.match(doi) or doi.lower() not in raw.lower():
        return None
    return doi


def parse_answer(text: str, references: list[str]) -> list[dict[str, Any]]:
    """One draft per reference the answer covers, in order; unknown numbers
    and fields are dropped, and so is any DOI not in the reference string."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise UnreadableAnswerError("no JSON object in the answer")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise UnreadableAnswerError("the answer isn't valid JSON") from exc
    entries = data.get("references")
    if not isinstance(entries, list):
        raise UnreadableAnswerError("the answer has no references list")
    drafts: dict[int, dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        n = entry.get("n")
        if not isinstance(n, int) or not 1 <= n <= len(references) or n in drafts:
            continue
        drafts[n] = {
            "position": n,
            "structured": _structure(entry),
            "doi": _doi_in(entry.get("doi"), references[n - 1]),
        }
    return [drafts[n] for n in sorted(drafts)]


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def disposition_of(
    drafts: list[dict[str, Any]], accepted: list[dict[str, Any]]
) -> Disposition:
    if not accepted:
        return Disposition.DISCARDED
    by_position = {d["position"]: d for d in drafts}
    unchanged = all(
        a["position"] in by_position
        and _same(a["structured"], by_position[a["position"]]["structured"])
        and a.get("doi") == by_position[a["position"]]["doi"]
        for a in accepted
    )
    return (
        Disposition.KEPT
        if unchanged and len(accepted) == len(drafts)
        else Disposition.EDITED
    )


# ── Drafting ──────────────────────────────────────────────────────────────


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


async def _references(
    db: AsyncSession, article_id: uuid.UUID
) -> list[ArticleReference]:
    found = await db.execute(
        select(ArticleReference)
        .where(ArticleReference.article_id == article_id)
        .order_by(ArticleReference.position)
    )
    return list(found.scalars())


async def draft(db: AsyncSession, article_id: uuid.UUID, user: User) -> dict[str, Any]:
    article = await service.get_article(db, article_id, user)
    raws = [r.raw for r in await _references(db, article.id)]
    if not raws:
        raise problem(
            422, "no-references", "No References", "The article has no references"
        )
    fields = {
        "assistant": ASSISTANT,
        "audience": Audience.STAFF,
        "requester_type": ActorType.USER,
        "requester_id": user.id,
        "journal_id": article.journal_id,
        "manuscript_id": article.manuscript_id,
    }
    await db.commit()  # release locks while the model writes
    answer = await run_in_threadpool(_call, fields, build_prompt(raws))
    run = await db.scalar(
        select(AIRun)
        .where(
            AIRun.journal_id == article.journal_id,
            AIRun.assistant == ASSISTANT,
            AIRun.requester_id == user.id,
            AIRun.status == AIRunStatus.SUCCEEDED,
        )
        .order_by(AIRun.created_at.desc())
        .limit(1)
    )
    try:
        drafts = parse_answer(answer, raws)
    except UnreadableAnswerError as exc:
        await record_disposition(db, run.id, Disposition.DISCARDED, by=user.id)
        await db.commit()
        raise problem(
            502,
            "unreadable-structure",
            "Unreadable Answer",
            "The model's answer couldn't be read; try again",
        ) from exc
    return {"run_id": run.id, "drafts": drafts}


# ── Deciding ──────────────────────────────────────────────────────────────


async def decide(
    db: AsyncSession,
    article_id: uuid.UUID,
    run_id: uuid.UUID,
    user: User,
    accepted: list[dict[str, Any]],
) -> list[ArticleReference]:
    article = await service.get_article(db, article_id, user)
    run = await db.get(AIRun, run_id)
    if (
        run is None
        or run.assistant != ASSISTANT
        or run.journal_id != article.journal_id
        or run.manuscript_id != article.manuscript_id
        or run.requester_id != user.id
    ):
        raise problem(404, "not-found", "Not Found", "No such draft")
    if run.disposition != Disposition.PENDING:
        raise problem(409, "decided", "Decided", "These drafts were already decided")

    refs = {r.position: r for r in await _references(db, article.id)}
    for a in accepted:
        if a["position"] not in refs:
            raise problem(
                422,
                "validation",
                "Invalid Reference",
                f"There is no reference {a['position']}",
                {"accepted": f"There is no reference {a['position']}"},
            )
        if a.get("doi") is not None and not _DOI.match(a["doi"]):
            raise problem(
                422,
                "validation",
                "Invalid DOI",
                "A DOI looks like 10.1234/something",
                {"accepted": "A DOI looks like 10.1234/something"},
            )
    try:
        drafts = parse_answer(run.output or "", [r.raw for r in refs.values()])
    except UnreadableAnswerError:
        drafts = []

    for a in accepted:
        row = refs[a["position"]]
        row.structured = _structure(a["structured"])
        row.doi = a.get("doi")
    await record_disposition(db, run.id, disposition_of(drafts, accepted), by=user.id)
    if accepted:
        service._touch(article)
        service._emit_updated(db, article, user, ["references"])
    await db.commit()
    return await _references(db, article.id)
