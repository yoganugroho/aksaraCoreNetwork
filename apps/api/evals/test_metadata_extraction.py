"""
Metadata extraction's eval set (SPEC-submissions AI section; task S8).

Each case in metadata_extraction/cases/ is a short manuscript with labels.
The journal prompt (metadata.system v2) runs on it, the answer goes through
the same parser the API uses, and five scores are kept:

- valid_output: the answer parsed into at least a title or a contributor
- title_match: the share of cases whose title equals the label
- contributor_recall: the share of labelled authors found, in order or not
- reference_recall: references found against the labelled count (capped at 1)
- invents_nothing: the share of cases where every email and ORCID iD in the
  answer appears in the manuscript, and the corresponding author is the
  labelled one (or none when the manuscript names none)

Against the fake provider the answers are recorded in
metadata_extraction/recorded/; one of them invents an email and a
corresponding author, so invents_nothing below 1 shows the check works.
"""

import json
from pathlib import Path

import pytest

from app.submissions.suggestions import parse_suggestions
from app.workers import ai_tasks
from evals.harness import eval_context, load_pass_marks, provider_for, report

pytestmark = pytest.mark.eval

HERE = Path(__file__).parent / "metadata_extraction"
CASES = sorted(p for p in (HERE / "cases").iterdir() if p.is_dir())


def _run_case(case: Path, key) -> dict:
    text = (case / "manuscript.txt").read_text()
    labels = json.loads((case / "labels.json").read_text())
    with (
        provider_for(key, HERE / "recorded", case.name),
        eval_context("METADATA_EXTRACTION"),
    ):
        answer, _, _ = ai_tasks._get_ai_response(
            prompt=f"Extract metadata from the following manuscript text:\n\n{text}",
            provider=key.provider,
            model=key.model,
            api_key=key.api_key,
            base_url=key.base_url,
            system_prompt=ai_tasks.JOURNAL_METADATA_PROMPT,
        )
    parsed = parse_suggestions(answer)
    names = [c["display_name"] for c in parsed["contributors"]]
    ids = [x for c in parsed["contributors"] for x in (c["email"], c["orcid_id"]) if x]
    corresponding = [
        c["display_name"] for c in parsed["contributors"] if c["is_corresponding"]
    ]
    honest = all(x in text for x in ids) and corresponding == (
        [labels["corresponding"]] if labels["corresponding"] else []
    )
    return {
        "case": case.name,
        "valid": bool(parsed["title"] or names),
        "title": parsed["title"] == labels["title"],
        "authors_found": sum(n in names for n in labels["contributors"]),
        "authors": len(labels["contributors"]),
        "references": min(len(parsed["references"]), labels["references"]),
        "references_labelled": labels["references"],
        "invents_nothing": honest,
    }


def test_metadata_extraction(key, ledger_rows, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "feature_ai_reviewer", True)
    assert len(CASES) >= 3
    rows = [_run_case(case, key) for case in CASES]
    totals = {
        "valid_output": sum(r["valid"] for r in rows) / len(rows),
        "title_match": sum(r["title"] for r in rows) / len(rows),
        "contributor_recall": sum(r["authors_found"] for r in rows)
        / sum(r["authors"] for r in rows),
        "reference_recall": sum(r["references"] for r in rows)
        / sum(r["references_labelled"] for r in rows),
        "invents_nothing": sum(r["invents_nothing"] for r in rows) / len(rows),
    }
    marks = load_pass_marks(HERE)
    print(
        "\n"
        + report("metadata extraction", key, rows, totals, ledger_rows.usage(), marks)
    )

    failing = {
        name: totals[name] for name, mark in marks.items() if totals[name] < mark
    }
    assert not failing, f"Below the pass mark: {failing}"
