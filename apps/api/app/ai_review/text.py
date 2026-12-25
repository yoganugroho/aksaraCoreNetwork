"""The text of a manuscript file (PDF or DOCX), split into sections."""

from __future__ import annotations

import re


def _pdf_text(pdf_bytes: bytes) -> dict[str, str]:
    """
    Extract text from PDF and parse into academic sections.

    Returns:
        {
            "full_text": "...",
            "title": "...",
            "abstract": "...",
            "introduction": "...",
            "methodology": "...",
            "results": "...",
            "discussion": "...",
            "conclusion": "...",
            "references": "...",
        }
    """
    import fitz  # PyMuPDF

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    pages_text = []
    for page in doc:
        pages_text.append(page.get_text())
    doc.close()

    full_text = "\n".join(pages_text)
    sections = parse_sections(full_text)
    sections["full_text"] = full_text[:50000]  # Cap at 50k chars for context window
    return sections


def _docx_text(docx_bytes: bytes) -> dict[str, str]:
    """Extract text from DOCX and parse into academic sections."""
    import io

    from docx import Document

    doc = Document(io.BytesIO(docx_bytes))
    full_text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    sections = parse_sections(full_text)
    sections["full_text"] = full_text[:50000]
    return sections


def extract_text(file_bytes: bytes, filename: str) -> dict[str, str]:
    """Route extraction to the right parser based on file extension."""
    name_lower = (filename or "").lower()
    if name_lower.endswith(".docx"):
        return _docx_text(file_bytes)
    return _pdf_text(file_bytes)  # Default: treat as PDF


def parse_sections(text: str) -> dict[str, str]:
    """
    Simple keyword-based section parser.
    Finds section boundaries by matching common academic headings.
    """
    section_patterns = {
        "abstract": r"\b(abstract)\b",
        "introduction": r"\b(introduction|background)\b",
        "methodology": r"\b(method(?:s|ology)|materials?\s+and\s+methods?)\b",
        "results": r"\b(results?|findings?)\b",
        "discussion": r"\b(discussion)\b",
        "conclusion": r"\b(conclusion(?:s)?|summary)\b",
        "references": r"\b(references?|bibliography)\b",
    }

    lines = text.split("\n")
    sections: dict[str, list[str]] = {k: [] for k in section_patterns}
    current_section: str | None = None

    for line in lines:
        line_lower = line.lower().strip()
        matched = False
        for section, pattern in section_patterns.items():
            if re.match(pattern, line_lower, re.IGNORECASE) and len(line_lower) < 80:
                current_section = section
                matched = True
                break
        if not matched and current_section:
            sections[current_section].append(line)

    return {k: "\n".join(v).strip()[:8000] for k, v in sections.items()}
