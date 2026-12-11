"""
Desk messages (SPEC-editorial-workflow R4, decision 5): the desk-reject and
return templates, and the return reasons, as instance-level data.

Templates are plain-text Jinja with a fixed set of placeholders. They are
rendered for the editor, who edits the text before sending; what is sent is
stored as sent.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Any

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment


class Kind(str, enum.Enum):
    DESK_REJECT = "DESK_REJECT"
    RETURN = "RETURN"


@dataclass(frozen=True)
class Template:
    id: str
    kind: Kind
    label: str
    text: str


PLACEHOLDERS = frozenset(
    {"author_name", "title", "number", "journal_name", "editor_name", "reasons"}
)

# id -> label. Return takes one or more (R3).
REASONS: dict[str, str] = {
    "out-of-scope": "The manuscript is outside the journal's scope",
    "formatting": "The manuscript doesn't follow the journal's format",
    "missing-files": "Files are missing",
    "missing-declarations": "Declarations are missing",
    "other": "Other (see below)",
}

_SIGN_OFF = "\n\nYours sincerely,\n{{ editor_name }}\n{{ journal_name }}"

TEMPLATES: dict[str, Template] = {
    t.id: t
    for t in (
        Template(
            "desk-reject-scope",
            Kind.DESK_REJECT,
            "Desk reject: out of scope",
            "Dear {{ author_name }},\n\n"
            "Thank you for submitting {{ number }}, “{{ title }}”, to "
            "{{ journal_name }}. After reading it, I have decided not to send it "
            "out for review, because it falls outside the journal's scope. "
            "This is not a judgement of the quality of the work, and I hope you "
            "find a suitable home for it." + _SIGN_OFF,
        ),
        Template(
            "desk-reject-general",
            Kind.DESK_REJECT,
            "Desk reject",
            "Dear {{ author_name }},\n\n"
            "Thank you for submitting {{ number }}, “{{ title }}”, to "
            "{{ journal_name }}. After reading it, I have decided not to send it "
            "out for review.\n\n[Your reasons]" + _SIGN_OFF,
        ),
        Template(
            "return-fixes",
            Kind.RETURN,
            "Return to the author for fixes",
            "Dear {{ author_name }},\n\n"
            "Thank you for submitting {{ number }}, “{{ title }}”, to "
            "{{ journal_name }}. Before it can go further, please fix the "
            "following and submit it again:\n"
            "{% for reason in reasons %}\n- {{ reason }}{% endfor %}" + _SIGN_OFF,
        ),
    )
}

_ENV = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)


def render(template_id: str, context: dict[str, Any]) -> str:
    """The template filled in for this manuscript. `context` holds exactly
    the placeholders; `reasons` is a list of reason labels."""
    assert set(context) == PLACEHOLDERS, sorted(set(context) ^ PLACEHOLDERS)
    return _ENV.from_string(TEMPLATES[template_id].text).render(**context)
