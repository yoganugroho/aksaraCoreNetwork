"""
The reference structuring's eval set (SPEC-publishing AI section; task PB9).

Each case in reference_structuring/cases/ is a list of reference strings.
The released prompt (reference_structuring.system) runs on it with the
prompt builder the API uses, and four scores are kept:

- readable_json: answers the API can read (parse_answer)
- one_draft_per_reference: answers with a draft for every reference
- no_invented_doi: DOIs in the answer that are written in their reference
  (parse_answer drops the others, so this counts the raw answer)
- year_found: drafts whose year is a four-digit year in their reference

Against the fake provider the answers are recorded in
reference_structuring/recorded/.
"""

import json
import re
from pathlib import Path

import pytest

from app.ai_gateway import gateway
from app.ai_gateway.prompts import get_prompt
from app.ai_gateway.providers import ChatRequest
from app.publishing.references import (
    ASSISTANT,
    TEMPLATE_ID,
    UnreadableAnswerError,
    build_prompt,
    parse_answer,
)
from evals.harness import eval_context, load_pass_marks, provider_for, report

pytestmark = pytest.mark.eval

HERE = Path(__file__).parent / "reference_structuring"
CASES = sorted(p for p in (HERE / "cases").iterdir() if p.is_dir())


def _raw_dois(answer: str) -> list[tuple[int, str]]:
    try:
        data = json.loads(answer[answer.find("{") : answer.rfind("}") + 1])
    except (json.JSONDecodeError, ValueError):
        return []
    return [(e.get("n"), e["doi"]) for e in data.get("references", []) if e.get("doi")]


def _run_case(case: Path, key) -> dict:
    refs = json.loads((case / "input.json").read_text())["references"]
    template = get_prompt(TEMPLATE_ID)
    with provider_for(key, HERE / "recorded", case.name), eval_context(ASSISTANT):
        answer = gateway.run(
            ChatRequest(
                model=key.model,
                system_prompt=template.text,
                prompt=build_prompt(refs),
                template_id=template.id,
            ),
            key=key,
            template=template,
        ).text
    try:
        drafts = parse_answer(answer, refs)
    except UnreadableAnswerError:
        return {
            "case": case.name,
            "json": False,
            "all": False,
            "dois": False,
            "years": 0.0,
        }
    dois = _raw_dois(answer)
    honest = all(
        isinstance(n, int)
        and 1 <= n <= len(refs)
        and doi.lower() in refs[n - 1].lower()
        for n, doi in dois
    )
    years = [
        bool(d["structured"]["year"])
        and re.fullmatch(r"\d{4}", d["structured"]["year"] or "") is not None
        and d["structured"]["year"] in refs[d["position"] - 1]
        for d in drafts
    ]
    return {
        "case": case.name,
        "json": True,
        "all": len(drafts) == len(refs),
        "dois": honest,
        "years": sum(years) / len(years) if years else 0.0,
    }


def test_reference_structuring(key, ledger_rows, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "feature_ai_reviewer", True)
    assert len(CASES) >= 3
    rows = [_run_case(case, key) for case in CASES]
    totals = {
        "readable_json": sum(r["json"] for r in rows) / len(rows),
        "one_draft_per_reference": sum(r["all"] for r in rows) / len(rows),
        "no_invented_doi": sum(r["dois"] for r in rows) / len(rows),
        "year_found": sum(r["years"] for r in rows) / len(rows),
    }
    marks = load_pass_marks(HERE)
    print(
        "\n"
        + report("reference structuring", key, rows, totals, ledger_rows.usage(), marks)
    )
    failing = {
        name: totals[name] for name, mark in marks.items() if totals[name] < mark
    }
    assert not failing, f"Below the pass mark: {failing}"
