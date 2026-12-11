"""
Identity scan of a review copy's text (SPEC-files R4 step 3; criterion 2; task F5).
No database: the fixtures are built here with PyMuPDF.
"""

import fitz
import pytest

from app.files.identity_scan import (
    AFFILIATION,
    CLEAN,
    EMAIL,
    HITS,
    NAME,
    NOT_SCANNED,
    ORCID,
    SHORT_NAME,
    Identity,
    scan_pdf,
)
from app.files.pdf_anonymize import PdfAnonymizeError

JANE = [
    Identity(NAME, "Jane Doe"),
    Identity(NAME, "Doe"),
    Identity(EMAIL, "jane.doe@example.org"),
    Identity(ORCID, "0000-0002-1825-0097"),
    Identity(AFFILIATION, "University of Testland"),
]


def _pdf(*pages: str) -> bytes:
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
    return doc.tobytes()


def _image_only_pdf(pages: int = 1) -> bytes:
    doc = fitz.open()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20), False)
    pix.clear_with(200)
    for _ in range(pages):
        doc.new_page().insert_image(fitz.Rect(72, 72, 300, 300), pixmap=pix)
    return doc.tobytes()


def _kinds(result) -> set[str]:
    return {hit.kind for hit in result.hits}


def test_name_and_email_on_the_title_page_are_hits():
    result = scan_pdf(
        _pdf("A study of things\nJane Doe, jane.doe@example.org", "Methods"), JANE
    )

    assert result.status == HITS
    assert {NAME, EMAIL} <= _kinds(result)
    assert {hit.page for hit in result.hits} == {1}
    # The excerpt is the original text around the match, not the normalised one.
    assert any("Jane Doe" in hit.excerpt for hit in result.hits)


def test_a_paper_without_identity_is_clean():
    result = scan_pdf(_pdf("A study of things", "Methods and results"), JANE)

    assert result.status == CLEAN
    assert result.hits == []


def test_the_page_number_is_the_page_of_the_match():
    result = scan_pdf(
        _pdf("Introduction", "Funded by the University of Testland"), JANE
    )

    assert [(hit.page, hit.kind) for hit in result.hits] == [(2, AFFILIATION)]


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("JOSÉ GARCÍA wrote this", "José García"),  # case
        ("José García wrote this", "Jose Garcia"),  # accents in the text
        ("Jose Garcia wrote this", "José García"),  # accents in the value
    ],
)
def test_matching_ignores_case_and_accents(text, value):
    result = scan_pdf(_pdf(text), [Identity(NAME, value)])

    assert result.status == HITS


def test_a_name_broken_over_two_lines_still_matches():
    result = scan_pdf(_pdf("by Jane\nDoe and others"), [Identity(NAME, "Jane Doe")])

    assert result.status == HITS


def test_matches_respect_word_boundaries():
    result = scan_pdf(
        _pdf("The likelihood of Doering effects"),
        [Identity(NAME, "Li"), Identity(NAME, "Doe")],
    )

    assert result.status == CLEAN


def test_a_name_under_three_characters_is_a_short_name_hit():
    result = scan_pdf(_pdf("As shown by Li, X. and Ng (2020)"), [Identity(NAME, "Li")])

    assert result.status == HITS
    assert _kinds(result) == {SHORT_NAME}


@pytest.mark.parametrize(
    "text",
    [
        "ORCID 0000-0002-1825-0097",
        "ORCID 0000000218250097",
        "https://orcid.org/0000-0002-1825-0097",
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        "0000-0002-1825-0097",
        "0000000218250097",
        "https://orcid.org/0000-0002-1825-0097",
    ],
)
def test_orcid_matches_with_and_without_hyphens(text, value):
    result = scan_pdf(_pdf(text), [Identity(ORCID, value)])

    assert _kinds(result) == {ORCID}


def test_orcid_with_an_x_check_digit():
    result = scan_pdf(
        _pdf("iD 0000-0001-5109-370x"), [Identity(ORCID, "0000-0001-5109-370X")]
    )

    assert result.status == HITS


def test_orcid_inside_a_longer_number_is_not_a_hit():
    result = scan_pdf(
        _pdf("Grant 900000002182500971"), [Identity(ORCID, "0000-0002-1825-0097")]
    )

    assert result.status == CLEAN


def test_empty_identity_values_are_ignored():
    result = scan_pdf(_pdf("A study"), [Identity(NAME, "  "), Identity(EMAIL, "")])

    assert result.status == CLEAN


def test_an_image_only_pdf_is_not_scanned_not_clean():
    result = scan_pdf(_image_only_pdf(2), JANE)

    assert result.status == NOT_SCANNED
    assert result.hits == []
    assert result.pages_without_text == [1, 2]


def test_pages_without_text_are_listed_when_others_have_text():
    data = _pdf("Introduction", "", "Results")

    result = scan_pdf(data, JANE)

    assert result.status == CLEAN
    assert result.pages_without_text == [2]


def test_a_corrupt_pdf_raises_the_anonymize_error():
    with pytest.raises(PdfAnonymizeError):
        scan_pdf(b"%PDF-1.7 not really", JANE)
