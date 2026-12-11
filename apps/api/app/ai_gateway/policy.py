"""
The policy check (SPEC-ai-gateway R2): rules as data, run in order, the
first refusal wins. It runs before any key is decrypted or any provider is
contacted.

Facts the gateway can't know yet come from callbacks later modules register:
`author_consented` (`submissions`) and `round_blind_mode` (`peer-review`).
Unregistered means fail closed.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from functools import cached_property
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.ai_run import Audience
from app.models.journal import BlindMode

if TYPE_CHECKING:
    from app.ai_gateway.gateway import Context
    from app.journal_setup.service import AIPolicy
    from app.models.ai_provider_config import AIProviderConfig

# What each refusal means, for job errors and the API problem's detail
REASONS = {
    "ai-disabled": "AI is turned off on this site.",
    "no-key": "No active AI provider key. Add your API key in Settings → AI Providers.",
    "journal-ai-off": "This journal does not use AI.",
    "assistant-not-allowed": "This journal does not allow this AI assistant.",
    "no-journal-key": "This journal has no AI provider key.",
    "provider-not-allowed": "This journal's policy does not allow its AI provider.",
    "no-author-consent": "The author has not agreed to AI use on this manuscript.",
    "blinded-input-required": "Reviewer-facing AI may only read the confirmed review copy.",
}

# Local providers (R5): in M1, Ollama, when the instance allows local models.
# "fake-local" is the fake provider standing in for one (tests and evals).
_LOCAL_PROVIDERS = frozenset({"ollama", "fake-local"})


class AIPolicyRefused(Exception):  # noqa: N818 (the name in SPEC-ai-gateway R2)
    """The policy refused the call; `reason` is one of REASONS."""

    def __init__(self, reason: str) -> None:
        super().__init__(REASONS.get(reason, reason))
        self.reason = reason


# ── Callbacks other modules register ───────────────────────────────────────

# (db, manuscript_id) -> did the author agree to AI use at submission?
author_consented: Callable[[Session, uuid.UUID], bool] | None = None
# (db, manuscript_id, requester_id) -> the blind mode of the requester's round
round_blind_mode: Callable[[Session, uuid.UUID, uuid.UUID | None], BlindMode] | None = (
    None
)


def register_author_consent(fn: Callable[[Session, uuid.UUID], bool]) -> None:
    global author_consented
    author_consented = fn


def register_round_blind_mode(
    fn: Callable[[Session, uuid.UUID, uuid.UUID | None], BlindMode],
) -> None:
    global round_blind_mode
    round_blind_mode = fn


# ── Facts, read lazily so a rule that doesn't apply costs no query ─────────


class Facts:
    def __init__(
        self, ctx: Context, db: Callable[[], Session], key_supplied: bool
    ) -> None:
        self.ctx = ctx
        self.key_supplied = key_supplied
        self._open = db
        self._db: Session | None = None

    @property
    def db(self) -> Session:
        if self._db is None:
            self._db = self._open()
        return self._db

    def close(self) -> None:
        if self._db is not None:
            self._db.close()

    @cached_property
    def policy(self) -> AIPolicy | None:
        from app.journal_setup.service import get_ai_policy_sync

        assert self.ctx.journal_id is not None
        return get_ai_policy_sync(self.db, self.ctx.journal_id)

    @cached_property
    def journal_config(self) -> AIProviderConfig | None:
        """The journal's default active key config (R3), never decrypted here."""
        from app.models.ai_provider_config import AIProviderConfig

        return (
            self.db.query(AIProviderConfig)
            .filter(
                AIProviderConfig.journal_id == self.ctx.journal_id,
                AIProviderConfig.is_default == True,  # noqa: E712
                AIProviderConfig.is_active == True,  # noqa: E712
            )
            .first()
        )


def is_local(provider: str) -> bool:
    return provider in _LOCAL_PROVIDERS and settings.feature_local_llm


# ── The rules (R2), in order ───────────────────────────────────────────────


def _ai_on(f: Facts) -> str | None:
    return None if settings.feature_ai_reviewer else "ai-disabled"


def _personal_owner_and_key(f: Facts) -> str | None:
    if f.ctx.journal_id is not None:
        return None
    from app.models.ai_provider_config import AIProviderConfig
    from app.models.manuscript import Manuscript

    if f.ctx.manuscript_id is not None:
        manuscript = f.db.get(Manuscript, f.ctx.manuscript_id)
        if manuscript is None or manuscript.owner_id != f.ctx.requester_id:
            return "no-key"
    if f.key_supplied:  # the caller already holds the requester's key
        return None
    has_key = (
        f.ctx.requester_id is not None
        and f.db.query(AIProviderConfig.id)
        .filter(
            AIProviderConfig.owner_id == f.ctx.requester_id,
            AIProviderConfig.is_active == True,  # noqa: E712
        )
        .first()
        is not None
    )
    return None if has_key else "no-key"


def _journal_ai_on(f: Facts) -> str | None:
    if f.ctx.journal_id is None:
        return None
    return None if f.policy is not None and f.policy.ai_enabled else "journal-ai-off"


def _assistant_allowed(f: Facts) -> str | None:
    if f.ctx.journal_id is None:
        return None
    assert f.policy is not None
    allowed = f.ctx.assistant in f.policy.allowed_assistants
    return None if allowed else "assistant-not-allowed"


def _journal_key(f: Facts) -> str | None:
    if f.ctx.journal_id is None:
        return None
    assert f.policy is not None
    config = f.journal_config
    if config is None:
        return "no-journal-key"
    if f.policy.local_only:
        return None if is_local(config.provider) else "provider-not-allowed"
    allowed = config.provider in f.policy.allowed_providers
    return None if allowed else "provider-not-allowed"


def _author_consent(f: Facts) -> str | None:
    if f.ctx.journal_id is None:
        return None
    assert f.policy is not None
    if not f.policy.author_consent_required:
        return None
    ok = (
        author_consented is not None
        and f.ctx.manuscript_id is not None
        and author_consented(f.db, f.ctx.manuscript_id)
    )
    return None if ok else "no-author-consent"


def _blinded_input(f: Facts) -> str | None:
    if f.ctx.journal_id is None or f.ctx.audience != Audience.REVIEWER:
        return None
    from app.files.review_copy import is_releasable
    from app.models.file import File

    if round_blind_mode is None or f.ctx.manuscript_id is None:
        return "blinded-input-required"
    mode = round_blind_mode(f.db, f.ctx.manuscript_id, f.ctx.requester_id)
    if mode != BlindMode.DOUBLE_BLIND:
        return None
    file = f.db.get(File, f.ctx.input_file_id) if f.ctx.input_file_id else None
    ok = (
        file is not None
        and file.manuscript_id == f.ctx.manuscript_id
        and (f.ctx.version_id is None or file.version_id == f.ctx.version_id)
        and is_releasable(file)
    )
    return None if ok else "blinded-input-required"


RULES: tuple[Callable[[Facts], str | None], ...] = (
    _ai_on,
    _personal_owner_and_key,
    _journal_ai_on,
    _assistant_allowed,
    _journal_key,
    _author_consent,
    _blinded_input,
)


def check(facts: Facts) -> str | None:
    """The first refusal reason, or None when every rule passes."""
    for rule in RULES:
        reason = rule(facts)
        if reason is not None:
            return reason
    return None
