"""
The R1 transition table as data (SPEC-editorial-workflow R1). `state.transition`
is the only code that reads it; a test compares it with the table in the spec.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass

from app.editorial_workflow import events as ew
from app.models.manuscript import EditorialState as State
from app.submissions.events import MANUSCRIPT_SUBMITTED, MANUSCRIPT_WITHDRAWN


class Role(str, enum.Enum):
    SUBMITTER = "submitter"
    HANDLING_EDITOR = "handling editor"
    EIC = "EIC"
    MANAGER = "manager"
    # A contributor flagged corresponding author (M2 delta 1)
    CORRESPONDING_AUTHOR = "corresponding author"


@dataclass(frozen=True)
class Row:
    from_state: State
    to_state: State
    requested_by: str  # module id
    roles: frozenset[Role]
    event: str
    # False when the requesting module emits the event itself, after the
    # transition (decisions R4 emits `decisions.decision.sent`).
    emits: bool = True


FINAL_STATES = frozenset(
    {State.DESK_REJECTED, State.REJECTED, State.WITHDRAWN, State.PUBLISHED}
)

# The states production and publishing move through (M2 delta 1).
_AFTER_ACCEPTANCE = frozenset(
    {State.ACCEPTED, State.IN_COPYEDIT, State.IN_PRODUCTION, State.SCHEDULED}
)

# The author may withdraw only from these (M2 delta 3); a published article is
# withdrawn in `publishing`.
BEFORE_ACCEPTANCE = frozenset(State) - FINAL_STATES - _AFTER_ACCEPTANCE

DECISION_SENT = "decisions.decision.sent"

_SUBMITTER = frozenset({Role.SUBMITTER})
_EDITORS = frozenset({Role.HANDLING_EDITOR, Role.EIC})
_EIC = frozenset({Role.EIC})
_AUTHOR = frozenset({Role.SUBMITTER, Role.CORRESPONDING_AUTHOR})
_PUBLISHERS = frozenset({Role.MANAGER, Role.EIC})

# Event names of the requesting modules, which emit them (M2 delta 1).
COPYEDIT_SENT = "production.copyedit.sent"
COPYEDIT_SKIPPED = "production.copyedit.skipped"
COPYEDIT_APPROVED = "production.copyedit.approved"
ARTICLE_SCHEDULED = "publishing.article.scheduled"
ARTICLE_UNSCHEDULED = "publishing.article.unscheduled"
ARTICLE_PUBLISHED = "publishing.article.published"

TABLE: tuple[Row, ...] = (
    Row(State.DRAFT, State.SUBMITTED, "submissions", _SUBMITTER, MANUSCRIPT_SUBMITTED),
    Row(
        State.SUBMITTED,
        State.DESK_REVIEW,
        "editorial_workflow",
        frozenset({Role.EIC, Role.MANAGER}),
        ew.DESK_REVIEW_STARTED,
    ),
    Row(
        State.DESK_REVIEW,
        State.DESK_REJECTED,
        "editorial_workflow",
        _EDITORS,
        ew.DESK_REJECTED,
    ),
    Row(
        State.DESK_REVIEW,
        State.RETURNED_TO_AUTHOR,
        "editorial_workflow",
        _EDITORS,
        ew.RETURNED,
    ),
    Row(
        State.RETURNED_TO_AUTHOR,
        State.SUBMITTED,
        "submissions",
        _SUBMITTER,
        MANUSCRIPT_SUBMITTED,
    ),
    Row(
        State.DESK_REVIEW,
        State.UNDER_REVIEW,
        "peer_review",
        _EDITORS,
        ew.REVIEW_STARTED,
    ),
    Row(
        State.UNDER_REVIEW,
        State.AWAITING_DECISION,
        "peer_review",
        _EDITORS,
        ew.REVIEW_CLOSED,
    ),
    Row(
        State.AWAITING_DECISION,
        State.UNDER_REVIEW,
        "peer_review",
        _EDITORS,
        ew.REVIEW_REOPENED,
    ),
    # Revisions only (version > 1); the desk-review action checks that (W3).
    Row(
        State.DESK_REVIEW,
        State.AWAITING_DECISION,
        "editorial_workflow",
        _EDITORS,
        ew.REVIEW_SKIPPED,
    ),
    # Who may: decisions R1 (only the EIC accepts or rejects).
    Row(
        State.AWAITING_DECISION,
        State.ACCEPTED,
        "decisions",
        _EIC,
        DECISION_SENT,
        emits=False,
    ),
    Row(
        State.AWAITING_DECISION,
        State.REJECTED,
        "decisions",
        _EIC,
        DECISION_SENT,
        emits=False,
    ),
    Row(
        State.AWAITING_DECISION,
        State.REVISION_REQUESTED,
        "decisions",
        _EDITORS,
        DECISION_SENT,
        emits=False,
    ),
    Row(
        State.REVISION_REQUESTED,
        State.SUBMITTED,
        "submissions",
        _SUBMITTER,
        MANUSCRIPT_SUBMITTED,
    ),
    # After acceptance (M2 delta 1)
    Row(
        State.ACCEPTED,
        State.IN_COPYEDIT,
        "production",
        _EDITORS,
        COPYEDIT_SENT,
        emits=False,
    ),
    Row(
        State.ACCEPTED,
        State.IN_PRODUCTION,
        "production",
        _EDITORS,
        COPYEDIT_SKIPPED,
        emits=False,
    ),
    Row(
        State.IN_COPYEDIT,
        State.IN_PRODUCTION,
        "production",
        _AUTHOR,
        COPYEDIT_APPROVED,
        emits=False,
    ),
    Row(
        State.IN_PRODUCTION,
        State.SCHEDULED,
        "publishing",
        _PUBLISHERS,
        ARTICLE_SCHEDULED,
        emits=False,
    ),
    Row(
        State.SCHEDULED,
        State.IN_PRODUCTION,
        "publishing",
        _PUBLISHERS,
        ARTICLE_UNSCHEDULED,
        emits=False,
    ),
    Row(
        State.SCHEDULED,
        State.PUBLISHED,
        "publishing",
        _PUBLISHERS,
        ARTICLE_PUBLISHED,
        emits=False,
    ),
    *(
        Row(s, State.WITHDRAWN, "submissions", _SUBMITTER, MANUSCRIPT_WITHDRAWN)
        for s in State
        if s in BEFORE_ACCEPTANCE
    ),
)

ROWS: dict[tuple[State, State], Row] = {(r.from_state, r.to_state): r for r in TABLE}
assert len(ROWS) == len(TABLE), "duplicate (from, to) in the transition table"
