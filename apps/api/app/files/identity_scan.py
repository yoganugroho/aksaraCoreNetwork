"""
Identity scan of a review copy's text (SPEC-files R4, step 3).

Pure function on bytes, no database or storage. scan_pdf searches every
page's text for the contributors' names, emails, ORCID iDs and affiliations
that the caller passes in, and reports where they occur. It never edits the
text (domain-model decision 2): the editor reads the report and decides.

Matching ignores case and accents, treats any run of whitespace (a line
break included) as one space, and only matches whole words, so "Li" is
found in "Li, X." but not in "likelihood". Names under three characters are
reported as SHORT_NAME so the editor can tell them from real hits.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.files.pdf_anonymize import _open

# Kinds of identity string; SHORT_NAME is assigned by the scan, not passed in.
NAME = "name"
EMAIL = "email"
ORCID = "orcid"
AFFILIATION = "affiliation"
SHORT_NAME = "short name"

# Result statuses, named as the review copy's anon_status values.
CLEAN = "CLEAN"
HITS = "HITS"
NOT_SCANNED = "NOT_SCANNED"

_SHORT_NAME_LENGTH = 3
_EXCERPT_CONTEXT = 40  # characters of original text on each side of a match
_ORCID_DIGITS = re.compile(r"(\d{4})-?(\d{4})-?(\d{4})-?(\d{3}[\dX])", re.IGNORECASE)


@dataclass(frozen=True)
class Identity:
    kind: str  # NAME, EMAIL, ORCID or AFFILIATION
    value: str


@dataclass(frozen=True)
class Hit:
    page: int  # 1-based
    kind: str
    excerpt: str


@dataclass
class ScanResult:
    status: str  # CLEAN, HITS or NOT_SCANNED
    hits: list[Hit] = field(default_factory=list)
    # Pages with no text layer (scanned images): nothing on them was checked.
    pages_without_text: list[int] = field(default_factory=list)


def _fold(text: str) -> str:
    """Case-folded, without accents. May change the length of the text."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def _normalise(text: str) -> tuple[str, list[int]]:
    """
    The folded text with whitespace runs collapsed to one space, and for
    each of its characters the index of the original character it came from,
    so a match can be shown in the original text.
    """
    out: list[str] = []
    origin: list[int] = []
    for i, char in enumerate(text):
        if char.isspace():
            if out and out[-1] != " ":
                out.append(" ")
                origin.append(i)
            continue
        for folded in _fold(char):
            out.append(folded)
            origin.append(i)
    return "".join(out), origin


def _whole_word(pattern: str) -> str:
    return rf"(?<!\w){pattern}(?!\w)"


def _pattern(identity: Identity) -> tuple[str, re.Pattern[str]] | None:
    """(kind to report, compiled pattern), or None for a value with nothing to find."""
    if identity.kind == ORCID:
        digits = _ORCID_DIGITS.search(identity.value)
        if digits is None:
            return None
        groups = [re.escape(g.casefold()) for g in digits.groups()]
        return ORCID, re.compile(_whole_word(r"[-\s]?".join(groups)))
    value, _ = _normalise(identity.value.strip())
    if not value:
        return None
    kind = identity.kind
    if kind == NAME and len(value) < _SHORT_NAME_LENGTH:
        kind = SHORT_NAME
    return kind, re.compile(_whole_word(re.escape(value)))


def _excerpt(text: str, start: int, end: int) -> str:
    lo = max(0, start - _EXCERPT_CONTEXT)
    hi = min(len(text), end + _EXCERPT_CONTEXT)
    snippet = " ".join(text[lo:hi].split())
    return f"{'…' if lo > 0 else ''}{snippet}{'…' if hi < len(text) else ''}"


def scan_pdf(data: bytes, identities: Iterable[Identity]) -> ScanResult:
    """
    Where the identity strings occur in the PDF's text. Raises
    PdfAnonymizeError for a file that can't be opened, like the strip does.
    """
    patterns = [p for p in (_pattern(i) for i in identities) if p is not None]
    doc = _open(data)
    try:
        hits: list[Hit] = []
        empty_pages: list[int] = []
        for page in doc:
            text = page.get_text()
            if not text.strip():
                empty_pages.append(page.number + 1)
                continue
            normalised, origin = _normalise(text)
            seen: set[tuple[str, int, int]] = set()
            for kind, pattern in patterns:
                for match in pattern.finditer(normalised):
                    start = origin[match.start()]
                    end = origin[match.end() - 1] + 1
                    if (kind, start, end) in seen:  # the same value passed twice
                        continue
                    seen.add((kind, start, end))
                    hits.append(Hit(page.number + 1, kind, _excerpt(text, start, end)))
        if hits:
            status = HITS
        elif len(empty_pages) == doc.page_count:
            status = NOT_SCANNED
        else:
            status = CLEAN
        return ScanResult(status, hits, empty_pages)
    finally:
        doc.close()
