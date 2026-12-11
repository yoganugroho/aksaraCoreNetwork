"""
Production rules kept as data (SPEC-production R1, R4, R5; task T2).
"""

from __future__ import annotations

from datetime import timedelta

from app.editorial_workflow.transitions import Role

# Who runs production: no new journal role in M2 (decision 1). Spec open
# question 1 (the manager too?) is answered here.
RUNS_PRODUCTION = frozenset({Role.HANDLING_EDITOR, Role.EIC})

# Who answers a copyedit round or a proof for the author (R2, R4)
ANSWERS_FOR_THE_AUTHOR = frozenset({Role.SUBMITTER, Role.CORRESPONDING_AUTHOR})

# The editor may sign off without the author after this, with a reason (decision 2)
SIGN_OFF_WITHOUT_AUTHOR_AFTER = timedelta(days=14)

# One reminder to the author after an unanswered request (R5)
REMIND_AUTHOR_AFTER = timedelta(days=7)
