"""
Saving journal settings (SPEC-journal-setup R1–R5, R7). Both PATCH
/journals/{id}/settings and the old PUT /journals/{id} save through
update_settings, so every change is validated and recorded the same way.
"""

from __future__ import annotations

import enum
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.events import Actor, emit
from app.journal_setup.branding import check_accent, check_font, check_template
from app.journal_setup.catalog import ASSISTANTS, REQUIRED_TO_OPEN
from app.journal_setup.events import AI_POLICY_CHANGED, SETTINGS_CHANGED, VALUE_FIELDS
from app.journal_setup.validators import (
    check_assistants,
    check_custom_domain,
    check_issn,
    check_language,
    check_license,
    check_providers,
    check_short_name,
)
from app.models.journal import BlindMode, Journal
from app.models.manuscript import Manuscript
from app.models.publishing import Article

AI_POLICY_FIELDS = frozenset(
    {
        "ai_enabled",
        "allowed_assistants",
        "allowed_providers",
        "ai_local_only",
        "author_disclosure_required",
        "author_consent_required",
    }
)

_EMAIL = TypeAdapter(EmailStr)


def _text(max_length: int | None = None) -> Callable[[Any], str]:
    def check(v: Any) -> str:
        if not isinstance(v, str):
            raise ValueError("Must be text")
        if max_length is not None and len(v) > max_length:
            raise ValueError(f"At most {max_length} characters")
        return v

    return check


def _name(v: Any) -> str:
    v = _text(255)(v)
    if not v.strip():
        raise ValueError("A journal needs a name")
    return v


def _email(v: Any) -> str:
    v = _text(255)(v)
    try:
        return str(_EMAIL.validate_python(v))
    except ValidationError:
        raise ValueError("Not a valid email address") from None


def _blind_mode(v: Any) -> BlindMode:
    try:
        return BlindMode(v)
    except ValueError:
        raise ValueError("Use SINGLE_BLIND or DOUBLE_BLIND") from None


def _in_range(low: int, high: int) -> Callable[[Any], int]:
    def check(v: Any) -> int:
        if not isinstance(v, int) or isinstance(v, bool) or not low <= v <= high:
            raise ValueError(f"Use a whole number from {low} to {high}")
        return v

    return check


def _bool(v: Any) -> bool:
    if not isinstance(v, bool):
        raise ValueError("Use true or false")
    return v


def _languages(v: Any) -> list[str]:
    if not isinstance(v, list):
        raise ValueError("Must be a list")
    return list(dict.fromkeys(check_language(tag) for tag in v))


# Field -> (checker, may be null). Every settable field is listed here.
_FIELDS: dict[str, tuple[Callable[[Any], Any], bool]] = {
    "name": (_name, False),
    "scope": (_text(), True),
    "review_guidelines": (_text(), True),
    "short_name": (check_short_name, False),
    "description": (_text(), True),
    "publisher": (_text(255), True),
    "issn_print": (check_issn, True),
    "issn_online": (check_issn, True),
    "contact_email": (_email, True),
    "author_guidelines": (_text(), True),
    "primary_language": (check_language, True),
    "other_languages": (_languages, False),
    "default_license": (check_license, True),
    "blind_mode": (_blind_mode, False),
    "reviewers_per_paper": (_in_range(1, 5), False),
    "review_days": (_in_range(7, 90), False),
    "allow_suggested_reviewers": (_bool, False),
    "require_coauthor_confirmation": (_bool, False),
    "open_for_submissions": (_bool, False),
    "ai_enabled": (_bool, False),
    "allowed_assistants": (check_assistants, False),
    "allowed_providers": (check_providers, False),
    "ai_local_only": (_bool, False),
    "author_disclosure_required": (_bool, False),
    "author_consent_required": (_bool, False),
    "site_template": (check_template, False),
    "site_font": (check_font, False),
    "site_accent": (check_accent, True),
    "custom_domain": (check_custom_domain, True),
}
SETTABLE_FIELDS = frozenset(_FIELDS)


def _invalid(
    code: int, title: str, detail: str, errors: dict[str, str]
) -> HTTPException:
    return HTTPException(
        status_code=code,
        detail={
            "type": "https://aksara.science/errors/validation",
            "title": title,
            "status": code,
            "detail": detail,
            "errors": [{"field": f, "message": m} for f, m in sorted(errors.items())],
        },
    )


def _plain(v: Any) -> Any:
    return v.value if isinstance(v, enum.Enum) else v


async def has_public_content(db: AsyncSession, journal_id: uuid.UUID) -> bool:
    """
    Whether addresses or file names already carry the journal's short name,
    so it can't change (spec decision 3): any manuscript in the journal, or an
    article that has been public (published or withdrawn; journal-setup M2
    delta 1), for a journal with only hand-entered or imported articles.
    """
    manuscripts = exists().where(Manuscript.journal_id == journal_id)
    public_articles = exists().where(
        Article.journal_id == journal_id,
        Article.status.in_(("PUBLISHED", "WITHDRAWN")),
    )
    return bool(await db.scalar(select(manuscripts | public_articles)))


def _check_fields(sent: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    values, errors = {}, {}
    for field, value in sent.items():
        check, nullable = _FIELDS[field]
        if value is None:
            if nullable:
                values[field] = None
            else:
                errors[field] = "Can't be empty"
            continue
        try:
            values[field] = check(value)
        except ValueError as exc:
            errors[field] = str(exc)
    return values, errors


def _check_merged(merged: Mapping[str, Any]) -> dict[str, str]:
    errors = {}
    if merged["ai_enabled"]:
        if not merged["allowed_assistants"]:
            errors["allowed_assistants"] = "AI needs at least one assistant"
        if not merged["ai_local_only"] and not merged["allowed_providers"]:
            errors["allowed_providers"] = "AI needs a provider, or local models only"
    if merged["open_for_submissions"]:
        for field in REQUIRED_TO_OPEN:
            if not merged[field]:
                errors[field] = "Required to open for submissions"
    return errors


async def update_settings(
    db: AsyncSession,
    journal: Journal,
    sent: Mapping[str, Any],
    *,
    actor_id: uuid.UUID,
) -> Journal:
    """
    Validate and save the fields sent, then commit. Field rules first, then
    the cross-field rules on the merged result, so one request can set
    everything at once. Emits one event per kind of change; nothing for a
    save that changes nothing.
    """
    values, errors = _check_fields(sent)
    if errors:
        raise _invalid(422, "Invalid Settings", "Some fields are not valid", errors)

    changed = sorted(
        f for f, v in values.items() if _plain(getattr(journal, f)) != _plain(v)
    )
    if not changed:
        return journal

    if "short_name" in changed:
        if await has_public_content(db, journal.id):
            raise _invalid(
                409,
                "Short Name Locked",
                "The journal has submissions or published articles, so its"
                " short name can't change",
                {
                    "short_name": "Locked once the journal has submissions or"
                    " published articles"
                },
            )
        taken = await db.scalar(
            select(
                exists().where(
                    Journal.short_name == values["short_name"], Journal.id != journal.id
                )
            )
        )
        if taken:
            raise _invalid(
                422,
                "Invalid Settings",
                "Some fields are not valid",
                {"short_name": "Another journal uses this short name"},
            )

    if "custom_domain" in changed and values["custom_domain"]:
        taken = await db.scalar(
            select(
                exists().where(
                    Journal.custom_domain == values["custom_domain"],
                    Journal.id != journal.id,
                )
            )
        )
        if taken:
            raise _invalid(
                422,
                "Invalid Settings",
                "Some fields are not valid",
                {"custom_domain": "Another journal uses this domain"},
            )

    merged = {f: values.get(f, getattr(journal, f)) for f in SETTABLE_FIELDS}
    errors = _check_merged(merged)
    if errors:
        raise _invalid(422, "Invalid Settings", "Some fields are missing", errors)

    old = {f: _plain(getattr(journal, f)) for f in changed}
    for field in changed:
        setattr(journal, field, values[field])

    actor = Actor.user(actor_id)
    for event_type, fields in (
        (SETTINGS_CHANGED, [f for f in changed if f not in AI_POLICY_FIELDS]),
        (AI_POLICY_CHANGED, [f for f in changed if f in AI_POLICY_FIELDS]),
    ):
        if fields:
            emit(
                db,
                event_type,
                journal_id=journal.id,
                actor=actor,
                payload={
                    "fields": fields,
                    "changes": {
                        f: {"old": old[f], "new": _plain(values[f])}
                        for f in fields
                        if f in VALUE_FIELDS
                    },
                },
            )
    try:
        await db.commit()
    except IntegrityError as exc:  # taken between the check and the save
        await db.rollback()
        field = "custom_domain" if "custom_domain" in str(exc.orig) else "short_name"
        message = {
            "custom_domain": "Another journal uses this domain",
            "short_name": "Another journal uses this short name",
        }[field]
        raise _invalid(
            422, "Invalid Settings", "Some fields are not valid", {field: message}
        ) from None
    await db.refresh(journal)
    return journal


# ── Accessors (R6): what other modules read; never the columns ─────────────


@dataclass(frozen=True)
class AIPolicy:
    ai_enabled: bool
    allowed_assistants: tuple[str, ...]
    allowed_providers: tuple[str, ...]
    local_only: bool
    author_disclosure_required: bool
    author_consent_required: bool


@dataclass(frozen=True)
class JournalSettings:
    journal_id: uuid.UUID
    name: str
    short_name: str
    scope: str | None
    review_guidelines: str | None
    description: str | None
    publisher: str | None
    issn_print: str | None
    issn_online: str | None
    contact_email: str | None
    author_guidelines: str | None
    primary_language: str | None
    other_languages: tuple[str, ...]
    default_license: str | None
    blind_mode: BlindMode
    reviewers_per_paper: int
    review_days: int
    allow_suggested_reviewers: bool
    require_coauthor_confirmation: bool
    open_for_submissions: bool
    ai_policy: AIPolicy


def _ai_policy(j: Journal) -> AIPolicy:
    return AIPolicy(
        ai_enabled=j.ai_enabled,
        allowed_assistants=tuple(j.allowed_assistants),
        allowed_providers=tuple(j.allowed_providers),
        local_only=j.ai_local_only,
        author_disclosure_required=j.author_disclosure_required,
        author_consent_required=j.author_consent_required,
    )


async def get_ai_policy(db: AsyncSession, journal_id: uuid.UUID) -> AIPolicy | None:
    journal = await db.get(Journal, journal_id)
    return _ai_policy(journal) if journal else None


def get_ai_policy_sync(db: Session, journal_id: uuid.UUID) -> AIPolicy | None:
    """get_ai_policy for sync code (the ai-gateway runs in Celery tasks)."""
    journal = db.get(Journal, journal_id)
    return _ai_policy(journal) if journal else None


async def get_journal_settings(
    db: AsyncSession, journal_id: uuid.UUID
) -> JournalSettings | None:
    j = await db.get(Journal, journal_id)
    if j is None:
        return None
    return JournalSettings(
        journal_id=j.id,
        name=j.name,
        short_name=j.short_name,
        scope=j.scope,
        review_guidelines=j.review_guidelines,
        description=j.description,
        publisher=j.publisher,
        issn_print=j.issn_print,
        issn_online=j.issn_online,
        contact_email=j.contact_email,
        author_guidelines=j.author_guidelines,
        primary_language=j.primary_language,
        other_languages=tuple(j.other_languages),
        default_license=j.default_license,
        blind_mode=j.blind_mode,
        reviewers_per_paper=j.reviewers_per_paper,
        review_days=j.review_days,
        allow_suggested_reviewers=j.allow_suggested_reviewers,
        require_coauthor_confirmation=j.require_coauthor_confirmation,
        open_for_submissions=j.open_for_submissions,
        ai_policy=_ai_policy(j),
    )


_ASSISTANT_NAMES = {a.id: a.name for a in ASSISTANTS}


def ai_policy_summary(policy: AIPolicy) -> list[str]:
    """The policy in plain words, as the public page and settings page show it."""
    lines = []
    if not policy.ai_enabled:
        lines.append("This journal does not use AI on submitted manuscripts.")
    else:
        names = ", ".join(_ASSISTANT_NAMES[a] for a in policy.allowed_assistants)
        lines.append(f"AI is used for: {names}.")
        if policy.local_only:
            lines.append(
                "AI runs only on this site's own servers; manuscripts are not "
                "sent to outside AI providers."
            )
        else:
            providers = ", ".join(policy.allowed_providers)
            lines.append(f"Manuscripts may be sent to these AI providers: {providers}.")
        if policy.author_consent_required:
            lines.append(
                "AI is used on a manuscript only if its author agrees at submission."
            )
    if policy.author_disclosure_required:
        lines.append("Authors must declare their own use of AI when they submit.")
    return lines
