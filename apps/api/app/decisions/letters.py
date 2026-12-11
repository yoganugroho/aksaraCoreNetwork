"""
Decision letters (SPEC-decisions R3; task D3).

A type's template is rendered once, when a draft starts or the editor asks
for it again, into the letter text the editor then edits. The reviews block
is built here from (alias, comments to the author) pairs only, so a template
can't reach a reviewer's name or confidential comments. Edited text is never
rendered again: reviewer text inside it can't act as a template.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

from app.decisions.catalog import PLACEHOLDERS, template_text

_ENV = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
NO_COMMENTS = "(No comments to the author.)"


def alias(number: int) -> str:
    return f"Reviewer {number}"


def reviews_block(reviews: list[tuple[int, str | None]]) -> str:
    """Each included review's comments to the author under its alias, in
    alias order."""
    return "\n\n".join(
        f"{alias(n)}:\n{(text or '').strip() or NO_COMMENTS}"
        for n, text in sorted(reviews, key=lambda r: r[0])
    )


def due_date(d: date | None) -> str:
    return f"{d.day} {d:%B %Y}" if d else ""


def render(type_id: str, context: dict[str, Any]) -> str:
    """The type's template filled in. `context` holds exactly the placeholders."""
    assert set(context) == PLACEHOLDERS, sorted(set(context) ^ PLACEHOLDERS)
    return _ENV.from_string(template_text(type_id)).render(**context).strip()
