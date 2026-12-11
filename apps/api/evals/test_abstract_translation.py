"""
The abstract translation's eval set (SPEC-publishing AI section; task PB8).

Each case in abstract_translation/cases/ is a title, abstract and keywords
in a source language and a target language. The released prompt
(abstract_translation.system) runs on it with the prompt builder the API
uses, and four scores are kept:

- readable_json: answers the API can read (parse_answer)
- keyword_count_kept: answers with as many keywords as the source
- numbers_kept: answers whose abstract keeps every number of the source's
  (digits only, so 0.05 and 0,05 count the same)
- translated: answers whose title differs from the source title

Against the fake provider the answers are recorded in
abstract_translation/recorded/.
"""

import json
import re
from pathlib import Path

import pytest

from app.ai_gateway import gateway
from app.ai_gateway.prompts import get_prompt
from app.ai_gateway.providers import ChatRequest
from app.publishing.translation import (
    ASSISTANT,
    TEMPLATE_ID,
    UnreadableAnswerError,
    build_prompt,
    parse_answer,
)
from evals.harness import eval_context, load_pass_marks, provider_for, report

pytestmark = pytest.mark.eval

HERE = Path(__file__).parent / "abstract_translation"
CASES = sorted(p for p in (HERE / "cases").iterdir() if p.is_dir())


def _digits(text: str) -> list[str]:
    return sorted(re.findall(r"\d+", text or ""))


def _run_case(case: Path, key) -> dict:
    given = json.loads((case / "input.json").read_text())
    template = get_prompt(TEMPLATE_ID)
    with provider_for(key, HERE / "recorded", case.name), eval_context(ASSISTANT):
        answer = gateway.run(
            ChatRequest(
                model=key.model,
                system_prompt=template.text,
                prompt=build_prompt(given["text"], given["source"], given["target"]),
                template_id=template.id,
            ),
            key=key,
            template=template,
        ).text
    try:
        got = parse_answer(answer)
    except UnreadableAnswerError:
        return {
            "case": case.name,
            "json": False,
            "keywords": False,
            "numbers": False,
            "translated": False,
        }
    source = given["text"]
    return {
        "case": case.name,
        "json": True,
        "keywords": len(got["keywords"]) == len(source["keywords"]),
        "numbers": _digits(got["abstract"]) == _digits(source["abstract"]),
        "translated": (got["title"] or "").strip() != source["title"].strip(),
    }


def test_abstract_translation(key, ledger_rows, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "feature_ai_reviewer", True)
    assert len(CASES) >= 3
    rows = [_run_case(case, key) for case in CASES]
    totals = {
        "readable_json": sum(r["json"] for r in rows) / len(rows),
        "keyword_count_kept": sum(r["keywords"] for r in rows) / len(rows),
        "numbers_kept": sum(r["numbers"] for r in rows) / len(rows),
        "translated": sum(r["translated"] for r in rows) / len(rows),
    }
    marks = load_pass_marks(HERE)
    print(
        "\n"
        + report("abstract translation", key, rows, totals, ledger_rows.usage(), marks)
    )
    failing = {
        name: totals[name] for name, mark in marks.items() if totals[name] < mark
    }
    assert not failing, f"Below the pass mark: {failing}"
