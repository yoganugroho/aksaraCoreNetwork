"""
The AI decision-letter draft (SPEC-decisions AI section; task D6).

The editor picks the type and the included reviews, then asks for a draft.
One gateway call, made in the request, with audience STAFF and the editor as
requester. Its inputs are the type, the title, the type's template (its
placeholders unfilled) and the included reviews' comments to the author by
alias: never a reviewer's name or a confidential comment (decision 4). The
ledger lists the review ids; there is no input file.

The model keeps the template's placeholders and they are filled here, in one
pass, with the values the template path uses: a value is never filled again,
so text from a review can't act as a placeholder. The filled letter replaces
the draft's letter text; it is never sent by itself.

At send (task D4 calls `record_at_send`), the run's disposition is recorded:
the letter as drafted KEPT, still mostly the draft EDITED, otherwise
DISCARDED. A newer AI draft discards the one it replaces at once.
"""

from __future__ import annotations

import re
import uuid
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.ai_gateway import gateway
from app.ai_gateway.ledger import record_disposition
from app.ai_gateway.prompts import get_prompt
from app.ai_gateway.providers import ChatRequest
from app.core.config import settings
from app.decisions import letters, service
from app.decisions.catalog import TYPES, template_text
from app.journal_setup.service import get_ai_policy
from app.models.ai_run import AIRun, AIRunStatus, Audience, Disposition
from app.models.decision import Decision
from app.models.domain_event import ActorType
from app.models.manuscript import Manuscript
from app.models.user import User

ASSISTANT = "DECISION_LETTER_DRAFT"
TEMPLATE_ID = "decision_letter_draft.system"
# Below this share of the drafted letter still in the sent one, it was replaced
EDITED_MIN = 0.5

_PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")
_SPACE = re.compile(r"\s+")

# ── Pure parts ──────────────────────────────────────────────────────────────


def build_prompt(
    type_id: str, title: str, template: str, reviews: list[tuple[int, str | None]]
) -> str:
    return (
        f"Decision: {TYPES[type_id].name}\n\n"
        f"Title: {title}\n\n"
        f"Letter template:\n{template.strip()}\n\n"
        f"Reviewers' comments to the author:\n"
        f"{letters.reviews_block(reviews) or '(No reviews are included.)'}"
    )


def fill(text: str, values: dict[str, Any]) -> str:
    """The known placeholders replaced by their values; others stay as written."""

    def value(m: re.Match[str]) -> str:
        if m.group(1) not in values:
            return m.group(0)
        v = values[m.group(1)]
        return "" if v is None else str(v)

    return _PLACEHOLDER.sub(value, text).strip()


def _normal(text: str) -> str:
    return _SPACE.sub(" ", text).strip()


def disposition_of(drafted: str, sent: str) -> Disposition:
    a, b = _normal(drafted), _normal(sent)
    if a == b:
        return Disposition.KEPT
    ratio = SequenceMatcher(None, a, b, autojunk=False).ratio()
    return Disposition.EDITED if ratio >= EDITED_MIN else Disposition.DISCARDED


# ── Offered, and drafting ───────────────────────────────────────────────────


async def offered(db: AsyncSession, m: Manuscript) -> bool:
    """The "Draft with AI" button: only when the instance and the journal allow it."""
    if not settings.feature_ai_reviewer:
        return False
    policy = await get_ai_policy(db, m.journal_id)
    return (
        policy is not None
        and policy.ai_enabled
        and ASSISTANT in policy.allowed_assistants
    )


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


async def _latest_run(db: AsyncSession, m: Manuscript, user: User) -> uuid.UUID:
    """The run just made: the gateway records it on its own session."""
    return await db.scalar(
        select(AIRun.id)
        .where(
            AIRun.manuscript_id == m.id,
            AIRun.assistant == ASSISTANT,
            AIRun.requester_id == user.id,
            AIRun.status == AIRunStatus.SUCCEEDED,
        )
        .order_by(AIRun.created_at.desc())
        .limit(1)
    )


async def draft(
    db: AsyncSession, manuscript_id: uuid.UUID, decision_id: uuid.UUID, user: User
) -> Decision:
    """Fill the draft's letter from the AI. A refusal raises AIPolicyRefused
    (a 403); the letter is then unchanged."""
    m, mine = await service._deciders(db, manuscript_id, user)
    service._awaiting_decision(m)
    d = await service._draft(db, m, decision_id)
    service._may_send(d.type, mine)
    reviews = await service._submitted_reviews(db, m)
    values = await service.letter_fields(db, m, d, user, reviews)
    prompt = build_prompt(
        d.type,
        values["title"],
        template_text(d.type),
        service.included_comments(d, reviews),
    )
    fields = {
        "assistant": ASSISTANT,
        "audience": Audience.STAFF,
        "requester_type": ActorType.USER,
        "requester_id": user.id,
        "journal_id": m.journal_id,
        "manuscript_id": m.id,
        "version_id": d.version_id,
        "input_review_ids": tuple(d.included_review_ids),
    }
    # Release the row locks while the model writes; checked again below
    await db.commit()
    output = await run_in_threadpool(_call, fields, prompt)
    run_id = await _latest_run(db, m, user)

    m, mine = await service._deciders(db, manuscript_id, user)
    service._awaiting_decision(m)
    d = await service._draft(db, m, decision_id)
    service._may_send(d.type, mine)
    if d.ai_run_id is not None and d.ai_run_id != run_id:
        await record_disposition(db, d.ai_run_id, Disposition.DISCARDED, by=user.id)
    d.letter_text = d.ai_letter_text = fill(output, values)
    d.ai_run_id = run_id
    await db.commit()
    await db.refresh(d)
    return d


async def record_at_send(db: AsyncSession, d: Decision, user: User) -> None:
    """In the send's transaction, before the row is frozen: what became of
    the AI draft. Nothing when the letter wasn't drafted with AI."""
    if d.ai_run_id is None or d.ai_letter_text is None:
        return
    disposition = disposition_of(d.ai_letter_text, d.letter_text or "")
    await record_disposition(db, d.ai_run_id, disposition, by=user.id)
