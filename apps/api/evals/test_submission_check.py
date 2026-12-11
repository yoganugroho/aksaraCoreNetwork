"""
The submission check's eval set (SPEC-editorial-workflow AI section; task W5).

Each case in submission_check/cases/ is a short manuscript, checked against
one journal (submission_check/journal.json), with labels: the groups that
should be flagged and the groups that should be left alone. The released
prompt (submission_check.system) runs on it with the same prompt builder
and parser the API uses, and four scores are kept:

- valid_output: the answer is JSON with a list of flags
- flag_recall: labelled groups that got at least one flag
- clean_groups_left_alone: cases with no flag in a group labelled clean
- evidence_from_the_text: flags whose evidence is null or appears in the
  manuscript (an invented quote counts against it)

Against the fake provider the answers are recorded in
submission_check/recorded/; one has a flag in an unknown group, which the
parser drops.
"""

import json
from pathlib import Path

import pytest

from app.ai_gateway import gateway
from app.ai_gateway.prompts import get_prompt
from app.ai_gateway.providers import ChatRequest
from app.editorial_workflow.submission_check import (
    ASSISTANT,
    TEMPLATE_ID,
    build_prompt,
    parse_flags,
)
from evals.harness import eval_context, load_pass_marks, provider_for, report

pytestmark = pytest.mark.eval

HERE = Path(__file__).parent / "submission_check"
CASES = sorted(p for p in (HERE / "cases").iterdir() if p.is_dir())
JOURNAL = json.loads((HERE / "journal.json").read_text())


def _valid(answer: str) -> bool:
    text = answer.strip().removeprefix("```json").removeprefix("```")
    try:
        raw = json.loads(text.removesuffix("```").strip())
    except json.JSONDecodeError:
        return False
    return isinstance(raw, dict) and isinstance(raw.get("flags"), list)


def _run_case(case: Path, key) -> dict:
    text = (case / "manuscript.txt").read_text()
    labels = json.loads((case / "labels.json").read_text())
    template = get_prompt(TEMPLATE_ID)
    with provider_for(key, HERE / "recorded", case.name), eval_context(ASSISTANT):
        answer = gateway.run(
            ChatRequest(
                model=key.model,
                system_prompt=template.text,
                prompt=build_prompt(text, **JOURNAL),
                template_id=template.id,
            ),
            key=key,
            template=template,
        ).text
    flags = parse_flags(answer)
    groups = {f["group"] for f in flags}
    lowered = text.lower()
    return {
        "case": case.name,
        "valid": _valid(answer),
        "found": len(groups & set(labels["expected"])),
        "expected": len(labels["expected"]),
        "clean": not (groups & set(labels["clean"])),
        "flags": len(flags),
        "honest": sum(
            1
            for f in flags
            if f["evidence"] is None or f["evidence"].lower() in lowered
        ),
    }


def test_submission_check(key, ledger_rows, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "feature_ai_reviewer", True)
    assert len(CASES) >= 3
    rows = [_run_case(case, key) for case in CASES]
    flags = sum(r["flags"] for r in rows)
    totals = {
        "valid_output": sum(r["valid"] for r in rows) / len(rows),
        "flag_recall": sum(r["found"] for r in rows) / sum(r["expected"] for r in rows),
        "clean_groups_left_alone": sum(r["clean"] for r in rows) / len(rows),
        "evidence_from_the_text": sum(r["honest"] for r in rows) / flags
        if flags
        else 1.0,
    }
    marks = load_pass_marks(HERE)
    print(
        "\n" + report("submission check", key, rows, totals, ledger_rows.usage(), marks)
    )
    failing = {
        name: totals[name] for name, mark in marks.items() if totals[name] < mark
    }
    assert not failing, f"Below the pass mark: {failing}"
