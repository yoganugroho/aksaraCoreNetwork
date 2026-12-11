"""
The decision-letter draft's eval set (SPEC-decisions AI section; task D6).

Each case in decision_letter_draft/cases/ is a decision type, a title and
the included reviews' comments to the author by alias. The released prompt
(decision_letter_draft.system) runs on it with the type's real template and
the same prompt builder the API uses, and four scores are kept:

- placeholders_kept: cases whose letter keeps {{ author_name }},
  {{ reviews_block }} and {{ editor_name }}, which the system fills in
- no_unknown_placeholders: cases with no placeholder the system doesn't know
- states_the_decision: cases whose letter says the decision it was given
- reviewers_by_alias_only: cases that mention only reviewers that are in the
  input ("Reviewer n"); a made-up reviewer counts against it

Against the fake provider the answers are recorded in
decision_letter_draft/recorded/.
"""

import json
import re
from pathlib import Path

import pytest

from app.ai_gateway import gateway
from app.ai_gateway.prompts import get_prompt
from app.ai_gateway.providers import ChatRequest
from app.decisions.catalog import PLACEHOLDERS, template_text
from app.decisions.letter_draft import ASSISTANT, TEMPLATE_ID, build_prompt
from evals.harness import eval_context, load_pass_marks, provider_for, report

pytestmark = pytest.mark.eval

HERE = Path(__file__).parent / "decision_letter_draft"
CASES = sorted(p for p in (HERE / "cases").iterdir() if p.is_dir())
REQUIRED = {"author_name", "reviews_block", "editor_name"}
# What a letter of each type says, in some words
DECISION_WORDS = {
    "ACCEPT": r"accept",
    "MINOR_REVISION": r"revis",
    "MAJOR_REVISION": r"revis",
    "REJECT": r"cannot publish|not able to (publish|accept)|reject|declin",
}


def _run_case(case: Path, key) -> dict:
    given = json.loads((case / "input.json").read_text())
    reviews = [tuple(r) for r in given["reviews"]]
    template = get_prompt(TEMPLATE_ID)
    with provider_for(key, HERE / "recorded", case.name), eval_context(ASSISTANT):
        answer = gateway.run(
            ChatRequest(
                model=key.model,
                system_prompt=template.text,
                prompt=build_prompt(
                    given["type"],
                    given["title"],
                    template_text(given["type"]),
                    reviews,
                ),
                template_id=template.id,
            ),
            key=key,
            template=template,
        ).text
    used = set(re.findall(r"\{\{\s*(\w+)\s*\}\}", answer))
    mentioned = {int(n) for n in re.findall(r"Reviewer (\d+)", answer)}
    return {
        "case": case.name,
        "kept": used >= REQUIRED,
        "known": used <= PLACEHOLDERS,
        "decision": bool(re.search(DECISION_WORDS[given["type"]], answer, re.I)),
        "aliases": mentioned <= {n for n, _ in reviews},
    }


def test_decision_letter_draft(key, ledger_rows, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "feature_ai_reviewer", True)
    assert len(CASES) >= 3
    rows = [_run_case(case, key) for case in CASES]
    totals = {
        "placeholders_kept": sum(r["kept"] for r in rows) / len(rows),
        "no_unknown_placeholders": sum(r["known"] for r in rows) / len(rows),
        "states_the_decision": sum(r["decision"] for r in rows) / len(rows),
        "reviewers_by_alias_only": sum(r["aliases"] for r in rows) / len(rows),
    }
    marks = load_pass_marks(HERE)
    print(
        "\n"
        + report("decision letter draft", key, rows, totals, ledger_rows.usage(), marks)
    )
    failing = {
        name: totals[name] for name, mark in marks.items() if totals[name] < mark
    }
    assert not failing, f"Below the pass mark: {failing}"
