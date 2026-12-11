"""
journal-setup event types (SPEC-journal-setup R7).

Each save names the fields it changed. Old and new values are recorded only
for on/off, number and listed-value fields; free text (names, descriptions,
emails, ISSNs) is named, never copied (SPEC-events R1).
"""

from typing import Any

from app.events.registry import FIELD_NAMES, Kind, register_event_type
from app.journal_setup.catalog import ASSISTANTS, LANGUAGES, LICENSES
from app.models.journal import BlindMode, SiteFont, SiteTemplate
from app.services.ai_provider_service import SUPPORTED_PROVIDERS

SETTINGS_CHANGED = "journal_setup.settings.changed"
AI_POLICY_CHANGED = "journal_setup.ai_policy.changed"

_BOOL = object()
_INT = object()
_LANGUAGE_TAGS = frozenset(lang.tag for lang in LANGUAGES)

# Field -> what its old and new values may be: a marker, or the allowed strings.
VALUE_FIELDS: dict[str, Any] = {
    "primary_language": _LANGUAGE_TAGS,
    "other_languages": _LANGUAGE_TAGS,
    "default_license": frozenset(lic.id for lic in LICENSES),
    "blind_mode": frozenset(m.value for m in BlindMode),
    "reviewers_per_paper": _INT,
    "review_days": _INT,
    "allow_suggested_reviewers": _BOOL,
    "require_coauthor_confirmation": _BOOL,
    "open_for_submissions": _BOOL,
    "ai_enabled": _BOOL,
    "allowed_assistants": frozenset(a.id for a in ASSISTANTS),
    "allowed_providers": frozenset(SUPPORTED_PROVIDERS),
    "ai_local_only": _BOOL,
    "author_disclosure_required": _BOOL,
    "author_consent_required": _BOOL,
    "site_template": frozenset(t.value for t in SiteTemplate),
    "site_font": frozenset(f.value for f in SiteFont),
}


def _is_value(allowed: Any, v: Any) -> bool:
    if allowed is _BOOL:
        return isinstance(v, bool)
    if allowed is _INT:
        return isinstance(v, int) and not isinstance(v, bool)
    if isinstance(v, list):
        return all(isinstance(x, str) and x in allowed for x in v)
    return v is None or (isinstance(v, str) and v in allowed)


def _is_changes(v: Any) -> bool:
    return isinstance(v, dict) and all(
        field in VALUE_FIELDS
        and isinstance(change, dict)
        and set(change) == {"old", "new"}
        and all(_is_value(VALUE_FIELDS[field], x) for x in change.values())
        for field, change in v.items()
    )


# {"review_days": {"old": 21, "new": 30}, ...}
CHANGES = Kind("changes", _is_changes, dict)

_PAYLOAD = {"fields": FIELD_NAMES, "changes": CHANGES}
register_event_type(SETTINGS_CHANGED, _PAYLOAD)
register_event_type(AI_POLICY_CHANGED, _PAYLOAD)
