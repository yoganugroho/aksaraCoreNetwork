"""
gateway.run(): the only code that calls an AI provider (SPEC-ai-gateway R1).

Order: context → policy check (R2) → key (R3) → URL safety check (in the
adapter) → provider call → ledger row (R4). A refusal writes a REFUSED row
and raises AIPolicyRefused before any key is decrypted.

Who asked and for what travels in a context that the task or route sets
(`with gateway.context(...)`). A call with no context is refused, never let
through silently.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, replace
from typing import Any, overload

from app.ai_gateway import ledger, policy, prices
from app.ai_gateway.keys import Key, NoKeyError, journal_key, personal_key
from app.ai_gateway.policy import AIPolicyRefused
from app.ai_gateway.prompts import Prompt
from app.ai_gateway.providers import Adapter, ChatRequest, ChatResult, get_adapter
from app.models.ai_run import AIRunStatus, Audience
from app.models.domain_event import ActorType

__all__ = [
    "AIPolicyRefused",
    "ChatRequest",
    "Context",
    "EmbeddingRequest",
    "Key",
    "NoGatewayContextError",
    "check",
    "context",
    "fake_provider",
    "resolve_key",
    "run",
]


class NoGatewayContextError(RuntimeError):
    """An AI call was made outside a gateway context."""


@dataclass(frozen=True)
class Context:
    assistant: str
    audience: Audience
    requester_type: ActorType
    requester_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    journal_id: uuid.UUID | None = None
    manuscript_id: uuid.UUID | None = None
    version_id: uuid.UUID | None = None
    input_file_id: uuid.UUID | None = None
    input_review_ids: tuple[str, ...] | None = None


@dataclass(frozen=True)
class EmbeddingRequest:
    text: str


_current: ContextVar[Context | None] = ContextVar("ai_gateway_context", default=None)
_fake: ContextVar[Adapter | None] = ContextVar("ai_gateway_fake", default=None)


@contextmanager
def context(**fields: Any) -> Iterator[Context]:
    """Run the block's AI calls on behalf of this requester and purpose."""
    ctx = Context(**fields)
    token = _current.set(ctx)
    try:
        yield ctx
    finally:
        _current.reset(token)


def enter(**fields: Any) -> Token[Context | None]:
    """context() for code that can't use a with-block (the Celery tasks)."""
    return _current.set(Context(**fields))


def leave(token: Token[Context | None]) -> None:
    _current.reset(token)


@contextmanager
def assistant(name: str) -> Iterator[Context]:
    """The current context, with another assistant (e.g. embeddings in a review)."""
    ctx = replace(current(), assistant=name)
    token = _current.set(ctx)
    try:
        yield ctx
    finally:
        _current.reset(token)


def current() -> Context:
    ctx = _current.get()
    if ctx is None:
        raise NoGatewayContextError(
            "AI call outside a gateway context: set one with gateway.context(...)"
        )
    return ctx


@contextmanager
def fake_provider(fake: Adapter) -> Iterator[Adapter]:
    """Tests and evals: providers "fake" (a cloud stand-in) and "fake-local"
    (a local one) answer with this adapter."""
    token = _fake.set(fake)
    try:
        yield fake
    finally:
        _fake.reset(token)


def _adapter(provider: str) -> Adapter:
    if provider in ("fake", "fake-local"):
        fake = _fake.get()
        if fake is None:
            raise ValueError(f"Unsupported AI provider: {provider}")
        return fake
    return get_adapter(provider)


def _row(ctx: Context) -> dict[str, Any]:
    return {
        "assistant": ctx.assistant,
        "journal_id": ctx.journal_id,
        "manuscript_id": ctx.manuscript_id,
        "version_id": ctx.version_id,
        "input_file_id": ctx.input_file_id,
        "input_review_ids": (
            None if ctx.input_review_ids is None else list(ctx.input_review_ids)
        ),
        "audience": ctx.audience,
        "requester_type": ctx.requester_type,
        "requester_id": ctx.requester_id,
        "job_id": ctx.job_id,
    }


def _refuse(row: dict[str, Any], reason: str) -> AIPolicyRefused:
    ledger.record(**row, status=AIRunStatus.REFUSED, reason=reason)
    return AIPolicyRefused(reason)


def _authorize(
    ctx: Context, row: dict[str, Any], key: Key | None, provider: str | None = None
) -> Key:
    """Run the policy, then pick the key: the journal's default config for a
    journal's manuscript, else the supplied key or the requester's own."""
    if ctx.journal_id is not None and key is not None:
        raise ValueError("Work on a journal's manuscript uses the journal's key only")
    facts = policy.Facts(ctx, ledger.sessions(), key_supplied=key is not None)
    try:
        reason = policy.check(facts)
        if reason is not None:
            raise _refuse(row, reason)
        if ctx.journal_id is not None:
            assert facts.journal_config is not None  # rule 5 passed
            return journal_key(facts.journal_config)
        if key is not None:
            return key
        try:
            return personal_key(facts.db, ctx.requester_id, provider)  # type: ignore[arg-type]
        except NoKeyError:
            raise _refuse(row, "no-key") from None
    finally:
        facts.close()


def check(**fields: Any) -> None:
    """
    The policy check alone, for a route that queues the work (R2: at the API a
    refusal is a 403). Decrypts nothing; a refusal writes a REFUSED row.
    """
    ctx = Context(**fields)
    facts = policy.Facts(ctx, ledger.sessions(), key_supplied=False)
    try:
        reason = policy.check(facts)
    finally:
        facts.close()
    if reason is not None:
        raise _refuse(_row(ctx), reason)


def resolve_key(provider: str | None = None) -> Key:
    """The key the current context's calls will use, after the policy check:
    for the Celery tasks, which hand the key to the review agents."""
    ctx = current()
    return _authorize(ctx, _row(ctx), None, provider)


def _hash(provider: str, body: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"provider": provider, "body": body}, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


@overload
def run(
    request: ChatRequest, *, key: Key | None = ..., template: Prompt | None = ...
) -> ChatResult: ...
@overload
def run(
    request: EmbeddingRequest, *, key: Key | None = ..., template: Prompt | None = ...
) -> list[float]: ...


def run(
    request: ChatRequest | EmbeddingRequest,
    *,
    key: Key | None = None,
    template: Prompt | None = None,
) -> ChatResult | list[float]:
    """
    Make one AI call and record it, after the policy check. On a journal's
    manuscript the journal's default key is used and no key may be passed;
    in personal mode, the passed key or the requester's own. A refusal raises
    AIPolicyRefused; a provider error is recorded as FAILED and re-raised.
    """
    ctx = current()
    is_chat = isinstance(request, ChatRequest)
    row = _row(ctx)
    row.update(
        prompt_template_id=(
            template.id if template else request.template_id if is_chat else None
        ),
        prompt_template_version=template.version if template else None,
    )

    key = _authorize(ctx, row, key)

    adapter = _adapter(key.provider)
    if is_chat:
        if not request.model:
            request = replace(request, model=key.model)
        model, body = request.model, adapter.body(request)
    else:
        model = adapter.embedding_model
        if model is None:
            return []  # no embeddings for this provider: no call, no row
        body = {"model": model, "input": request.text}
    row.update(
        provider=key.provider,
        model=model,
        key_source=key.source,
        input_hash=_hash(key.provider, body),
    )

    started = time.monotonic()
    try:
        if is_chat:
            result: ChatResult | list[float] = adapter.chat(
                request, api_key=key.api_key, base_url=key.base_url
            )
        else:
            result = adapter.embed(
                request.text, api_key=key.api_key, base_url=key.base_url
            )
    except Exception as exc:
        ledger.record(
            **row,
            status=AIRunStatus.FAILED,
            reason=type(exc).__name__[:100],
            latency_ms=_ms(started),
        )
        raise

    tokens_in = result.tokens_in if is_chat else None
    tokens_out = result.tokens_out if is_chat else None
    run_id = ledger.record(
        **row,
        status=AIRunStatus.SUCCEEDED,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=prices.cost(key.provider, model, tokens_in, tokens_out),
        latency_ms=_ms(started),
        output=result.text if is_chat else None,
    )
    return replace(result, run_id=run_id) if is_chat else result


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
