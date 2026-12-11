"""
Decision types, letter templates and revision due dates (SPEC-decisions R1,
R3; decisions 1, 2 and 6), kept as data. Who may send each type must stay
within the editorial-workflow transition table, which a test checks.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from app.editorial_workflow.transitions import Role
from app.models.manuscript import EditorialState

TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "templates" / "decisions"

# What a letter template may use. `reviews_block` is rendered on the server
# from the included reviews' comments to the author, by alias (R3).
PLACEHOLDERS = frozenset(
    {
        "author_name",
        "title",
        "number",
        "journal_name",
        "editor_name",
        "due_date",
        "reviews_block",
    }
)


@dataclass(frozen=True)
class DecisionType:
    id: str
    name: str
    target: EditorialState
    # Who may send it (decision 1); others may only recommend it
    roles: frozenset[Role]
    # Shown to the author, not enforced in M1 (decision 6). None: not a revision
    revision_due: timedelta | None = None

    @property
    def template(self) -> Path:
        return TEMPLATE_DIR / f"{self.id.lower()}.txt"


_EIC = frozenset({Role.EIC})
_EDITORS = frozenset({Role.HANDLING_EDITOR, Role.EIC})

TYPES: dict[str, DecisionType] = {
    t.id: t
    for t in (
        DecisionType("ACCEPT", "Accept", EditorialState.ACCEPTED, _EIC),
        DecisionType(
            "MINOR_REVISION",
            "Minor revision",
            EditorialState.REVISION_REQUESTED,
            _EDITORS,
            timedelta(days=14),
        ),
        DecisionType(
            "MAJOR_REVISION",
            "Major revision",
            EditorialState.REVISION_REQUESTED,
            _EDITORS,
            timedelta(days=60),
        ),
        DecisionType("REJECT", "Reject", EditorialState.REJECTED, _EIC),
    )
}


def template_text(type_id: str) -> str:
    """The instance-level letter template for a type (decision 2)."""
    return TYPES[type_id].template.read_text(encoding="utf-8")
