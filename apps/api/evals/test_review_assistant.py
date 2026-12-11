"""
The review assistant's eval set (SPEC-ai-gateway R7; task G9).

Each case in review_assistant/cases/ is a short manuscript with labels (the
recommendations a competent reviewer could give). The full six-agent
pipeline runs on it, and three scores are kept:

- valid_output: the run produced a usable review (the same check the job
  applies: most specialists answered, the meta-reviewer gave a valid
  recommendation)
- quote_grounding: the share of quotations in the specialists' comments
  (passages in double quotes) and of their evidence quotes found in the
  manuscript
- recommendation_agreement: the share of valid runs whose recommendation is
  one the labels accept

The pass marks are in review_assistant/pass_marks.json. Against the fake
provider the answers are recorded in review_assistant/recorded/; one of
them quotes a sentence the manuscript doesn't contain, so grounding below
1 shows the check works.
"""

import json
import re
import uuid
from pathlib import Path

import pytest

from app.services.review_agents.evidence_validator import validate_agent_evidence
from app.workers import ai_tasks
from evals.harness import eval_context, load_pass_marks, provider_for, report

pytestmark = pytest.mark.eval

HERE = Path(__file__).parent / "review_assistant"
CASES = sorted(p for p in (HERE / "cases").iterdir() if p.is_dir())
QUOTED = re.compile(r'"([^"]{20,300})"')


def _sections(text: str) -> dict[str, str]:
    """What the job builds from an uploaded file, from plain text."""
    sections = ai_tasks._parse_sections(text)
    sections["title"] = text.strip().splitlines()[0]
    sections["full_text"] = text
    return sections


def _run_case(case: Path, key) -> dict:
    text = (case / "manuscript.txt").read_text()
    labels = json.loads((case / "labels.json").read_text())
    with (
        provider_for(key, HERE / "recorded", case.name),
        eval_context("PERSONAL_REVIEW"),
    ):
        try:
            result, agents = ai_tasks._run_multi_agent_review(
                job_id=f"eval-{case.name}",
                manuscript_uuid=uuid.uuid4(),
                sections=_sections(text),
                provider=key.provider,
                model=key.model,
                api_key=key.api_key,
                base_url=key.base_url,
                owner_id=str(uuid.uuid4()),
                db=None,
            )
        except ai_tasks.ReviewIncompleteError as exc:
            return {"case": case.name, "valid": False, "error": str(exc)[:120]}

    specialists = [a for a in agents if a.agent_name != "meta_reviewer_agent"]
    comments = [c for a in specialists for c in a.comments]
    # Quotations only: passages in double quotes and the evidence quotes, not
    # the validator's "the authors state ..." paraphrase heuristics
    quotes = [q for c in comments for q in QUOTED.findall(c.content or "")]
    quotes += [c.evidence_quote for c in comments if c.evidence_quote]
    grounding = validate_agent_evidence(
        "review_assistant", [f'"{q}"' for q in quotes], text
    )
    recommendation = result["recommendation"]
    return {
        "case": case.name,
        "valid": True,
        "recommendation": recommendation,
        "agrees": recommendation in labels["acceptable_recommendations"],
        "quotes": grounding.total_citations,
        "quotes_found": grounding.verified_count,
    }


def test_review_assistant(key, ledger_rows, offline_pipeline):
    assert len(CASES) >= 5
    rows = [_run_case(case, key) for case in CASES]

    valid = [r for r in rows if r["valid"]]
    quotes = sum(r["quotes"] for r in valid)
    totals = {
        "valid_output": len(valid) / len(rows),
        "quote_grounding": (
            sum(r["quotes_found"] for r in valid) / quotes if quotes else 0.0
        ),
        "recommendation_agreement": (
            sum(r["agrees"] for r in valid) / len(valid) if valid else 0.0
        ),
    }
    marks = load_pass_marks(HERE)
    print(
        "\n" + report("review assistant", key, rows, totals, ledger_rows.usage(), marks)
    )

    failing = {
        name: totals[name] for name, mark in marks.items() if totals[name] < mark
    }
    assert not failing, f"Below the pass mark: {failing}"
