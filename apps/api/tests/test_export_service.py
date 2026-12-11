"""
Unit tests for app.services.export_service

Covers all three export formats:
  - export_review_markdown  (pure string output, no external deps)
  - export_review_json      (JSON roundtrip)
  - export_review_docx      (DOCX bytes, inspected via python-docx)
  - export_review_pdf       (PDF bytes, text read back with PyMuPDF)
"""
from __future__ import annotations

import json

import pytest

from app.services.export_service import (
    export_review_docx,
    export_review_json,
    export_review_markdown,
    export_review_pdf,
)

# ── Sample data ───────────────────────────────────────────────────────────────

REVIEW_RESULT = {
    "_provider": "openai",
    "_model": "gpt-4o",
    "summary": {
        "objective_methodology_findings": "This study investigates coral reef decline.",
        "main_contribution": "Longitudinal dataset spanning a decade.",
    },
    "recommendation": "major_revision",
    "recommendation_justification": "The sample size is insufficient.",
    "scores": {
        "novelty": 6,
        "methodology": 5,
        "clarity": 7,
        "references_quality": 8,
        "significance": 6,
        "overall": 6,
    },
    "major_comments": [
        "The statistical model is underpowered.",
        "Control groups are not adequately described.",
    ],
    "minor_comments": [
        "Figure 3 caption is missing units.",
        "Reference [12] appears twice.",
    ],
    "required_revisions": [
        "Increase sample size to n≥100.",
    ],
}

SAMPLE_COMMENTS = [
    {
        "agent_name": "scope_review",
        "severity": "major",
        "section": "Introduction",
        "content": "The scope lacks clarity on geographic coverage.",
    },
    {
        "agent_name": "methodology_review",
        "severity": "minor",
        "section": "Methods",
        "content": "Statistical test choice should be justified.",
    },
]

TITLE = "Coral Reef Decline Study 2024"


# ── export_review_markdown ────────────────────────────────────────────────────

def test_markdown_contains_title():
    md = export_review_markdown(TITLE, REVIEW_RESULT)
    assert TITLE in md


def test_markdown_contains_recommendation():
    md = export_review_markdown(TITLE, REVIEW_RESULT)
    assert "MAJOR REVISION" in md


def test_markdown_contains_summary():
    md = export_review_markdown(TITLE, REVIEW_RESULT)
    assert "coral reef decline" in md


def test_markdown_contains_provider():
    md = export_review_markdown(TITLE, REVIEW_RESULT)
    assert "openai" in md
    assert "gpt-4o" in md


def test_markdown_contains_scores_table():
    md = export_review_markdown(TITLE, REVIEW_RESULT)
    assert "| Criterion | Score |" in md
    assert "Novelty" in md
    assert "6" in md


def test_markdown_contains_major_comments():
    md = export_review_markdown(TITLE, REVIEW_RESULT)
    assert "The statistical model is underpowered." in md


def test_markdown_contains_minor_comments():
    md = export_review_markdown(TITLE, REVIEW_RESULT)
    assert "Figure 3 caption is missing units." in md


def test_markdown_contains_required_revisions():
    md = export_review_markdown(TITLE, REVIEW_RESULT)
    assert "Increase sample size to n≥100." in md


def test_markdown_contains_agent_comments_when_provided():
    md = export_review_markdown(TITLE, REVIEW_RESULT, SAMPLE_COMMENTS)
    assert "The scope lacks clarity on geographic coverage." in md
    assert "Statistical test choice should be justified." in md


def test_markdown_no_agent_section_without_comments():
    md = export_review_markdown(TITLE, REVIEW_RESULT, None)
    assert "Detailed Agent Comments" not in md


def test_markdown_footer():
    md = export_review_markdown(TITLE, REVIEW_RESULT)
    assert "Aksara Core Network" in md


def test_markdown_empty_title():
    md = export_review_markdown("", REVIEW_RESULT)
    assert "Untitled" in md


def test_markdown_no_scores():
    result = {**REVIEW_RESULT, "scores": {}}
    md = export_review_markdown(TITLE, result)
    assert "## Scores" not in md


def test_markdown_no_major_comments():
    result = {**REVIEW_RESULT, "major_comments": []}
    md = export_review_markdown(TITLE, result)
    assert "## Major Comments" not in md


def test_markdown_accept_recommendation():
    result = {**REVIEW_RESULT, "recommendation": "accept"}
    md = export_review_markdown(TITLE, result)
    assert "ACCEPT" in md


def test_markdown_returns_string():
    md = export_review_markdown(TITLE, REVIEW_RESULT)
    assert isinstance(md, str)
    assert len(md) > 100


# ── export_review_json ────────────────────────────────────────────────────────

def test_json_is_valid_json():
    output = export_review_json(TITLE, REVIEW_RESULT)
    parsed = json.loads(output)  # Should not raise
    assert isinstance(parsed, dict)


def test_json_contains_title():
    output = export_review_json(TITLE, REVIEW_RESULT)
    parsed = json.loads(output)
    assert parsed["manuscript_title"] == TITLE


def test_json_contains_review():
    output = export_review_json(TITLE, REVIEW_RESULT)
    parsed = json.loads(output)
    assert "review" in parsed
    assert parsed["review"]["recommendation"] == "major_revision"


def test_json_contains_comments():
    output = export_review_json(TITLE, REVIEW_RESULT, SAMPLE_COMMENTS)
    parsed = json.loads(output)
    assert len(parsed["comments"]) == 2


def test_json_empty_comments_default():
    output = export_review_json(TITLE, REVIEW_RESULT)
    parsed = json.loads(output)
    assert parsed["comments"] == []


def test_json_preserves_scores():
    output = export_review_json(TITLE, REVIEW_RESULT)
    parsed = json.loads(output)
    assert parsed["review"]["scores"]["novelty"] == 6


def test_json_indented_output():
    output = export_review_json(TITLE, REVIEW_RESULT)
    # Should be pretty-printed (indented)
    assert "\n" in output
    assert "  " in output


def test_json_handles_non_serializable_via_str():
    """default=str should handle non-serializable types gracefully."""
    import uuid
    result_with_uuid = {**REVIEW_RESULT, "id": uuid.uuid4()}
    output = export_review_json(TITLE, result_with_uuid)
    parsed = json.loads(output)
    assert "id" in parsed["review"]


# ── export_review_docx ────────────────────────────────────────────────────────

def test_docx_returns_bytes():
    data = export_review_docx(TITLE, REVIEW_RESULT)
    assert isinstance(data, bytes)
    assert len(data) > 0


def test_docx_is_valid_docx():
    """Valid DOCX starts with PK (zip magic bytes)."""
    data = export_review_docx(TITLE, REVIEW_RESULT)
    assert data[:2] == b"PK"


def test_docx_contains_title_text():
    from docx import Document
    import io

    data = export_review_docx(TITLE, REVIEW_RESULT)
    doc = Document(io.BytesIO(data))
    all_text = "\n".join(p.text for p in doc.paragraphs)
    assert TITLE in all_text


def test_docx_contains_recommendation():
    from docx import Document
    import io

    data = export_review_docx(TITLE, REVIEW_RESULT)
    doc = Document(io.BytesIO(data))
    all_text = "\n".join(p.text for p in doc.paragraphs)
    assert "MAJOR REVISION" in all_text


def test_docx_contains_major_comment():
    from docx import Document
    import io

    data = export_review_docx(TITLE, REVIEW_RESULT)
    doc = Document(io.BytesIO(data))
    all_text = "\n".join(p.text for p in doc.paragraphs)
    assert "The statistical model is underpowered." in all_text


def test_docx_contains_scores_table():
    from docx import Document
    import io

    data = export_review_docx(TITLE, REVIEW_RESULT)
    doc = Document(io.BytesIO(data))
    # Tables should have at least the header row + score rows
    assert len(doc.tables) >= 1
    table_text = " ".join(
        cell.text for row in doc.tables[0].rows for cell in row.cells
    )
    assert "Novelty" in table_text


def test_docx_with_agent_comments():
    from docx import Document
    import io

    data = export_review_docx(TITLE, REVIEW_RESULT, SAMPLE_COMMENTS)
    doc = Document(io.BytesIO(data))
    all_text = "\n".join(p.text for p in doc.paragraphs)
    assert "The scope lacks clarity on geographic coverage." in all_text


def test_docx_empty_title_uses_untitled():
    from docx import Document
    import io

    data = export_review_docx("", REVIEW_RESULT)
    doc = Document(io.BytesIO(data))
    all_text = "\n".join(p.text for p in doc.paragraphs)
    assert "Untitled" in all_text


def test_docx_footer():
    from docx import Document
    import io

    data = export_review_docx(TITLE, REVIEW_RESULT)
    doc = Document(io.BytesIO(data))
    all_text = "\n".join(p.text for p in doc.paragraphs)
    assert "Aksara Core Network" in all_text


def test_docx_accept_recommendation_green():
    """Accept → no exception raised (colour branch exercised)."""
    result = {**REVIEW_RESULT, "recommendation": "accept"}
    data = export_review_docx(TITLE, result)
    assert isinstance(data, bytes)


def test_docx_reject_recommendation_red():
    result = {**REVIEW_RESULT, "recommendation": "reject"}
    data = export_review_docx(TITLE, result)
    assert isinstance(data, bytes)


# ── export_review_pdf ─────────────────────────────────────────────────────────


def _pdf_text(data: bytes) -> str:
    import fitz

    with fitz.open(stream=data, filetype="pdf") as doc:
        return "\n".join(page.get_text() for page in doc)


def test_pdf_is_valid_pdf():
    data = export_review_pdf(TITLE, REVIEW_RESULT, SAMPLE_COMMENTS)
    assert data.startswith(b"%PDF-")


def test_pdf_has_same_sections_as_markdown():
    text = _pdf_text(export_review_pdf(TITLE, REVIEW_RESULT, SAMPLE_COMMENTS))
    for heading in (
        "Peer Review Report",
        "Summary",
        "Recommendation",
        "Scores",
        "Major Comments",
        "Minor Comments",
        "Required Revisions",
        "Detailed Agent Comments",
    ):
        assert heading in text, heading


def test_pdf_contains_points_and_agent_comments():
    text = _pdf_text(export_review_pdf(TITLE, REVIEW_RESULT, SAMPLE_COMMENTS))
    assert TITLE in text
    assert "MAJOR REVISION" in text
    assert "The statistical model is underpowered." in text
    assert "The scope lacks clarity on geographic coverage." in text
    assert "Methods" in text


def test_pdf_renders_accented_and_symbol_text():
    """Indonesian/Portuguese authors and symbols like ≥ must survive."""
    result = {
        **REVIEW_RESULT,
        "major_comments": ["A análise de regressão não é robusta (n≥100)."],
    }
    text = _pdf_text(export_review_pdf("Pengaruh Iklim — Avaliação", result))
    assert "A análise de regressão não é robusta (n≥100)." in text
    assert "Pengaruh Iklim — Avaliação" in text


def test_pdf_escapes_html_in_content():
    """Review text is data, not markup: tags show up literally."""
    result = {**REVIEW_RESULT, "minor_comments": ["Use <b>bold</b> & <i>care</i>"]}
    text = _pdf_text(export_review_pdf(TITLE, result))
    assert "Use <b>bold</b> & <i>care</i>" in text


def test_pdf_long_review_spans_pages():
    result = {**REVIEW_RESULT, "minor_comments": [f"Point {i}." for i in range(200)]}
    data = export_review_pdf(TITLE, result)
    import fitz

    with fitz.open(stream=data, filetype="pdf") as doc:
        assert doc.page_count > 1
    assert "Point 199." in _pdf_text(data)


def test_pdf_empty_title_uses_untitled():
    assert "Untitled" in _pdf_text(export_review_pdf("", REVIEW_RESULT))
