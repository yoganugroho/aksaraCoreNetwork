"""
PDF strip and check (SPEC-files R4 steps 1-2; criterion 1; task F4).
No database: the fixtures are built here with PyMuPDF.
"""

import fitz
import pytest

from app.files.pdf_anonymize import (
    PdfAnonymizeError,
    check_active_content,
    check_pdf,
    strip_active_content,
    strip_pdf,
)

CANARY = "Qzxwcanaryauthor"
PAGE_TEXT = ["Methods and results", "Discussion of the findings"]


def _decompressed(data: bytes) -> bytes:
    """The whole file with every stream decompressed."""
    doc = fitz.open(stream=data, filetype="pdf")
    return doc.tobytes(expand=255)


def _contains_canary(data: bytes) -> bool:
    raw = _decompressed(data)
    forms = [CANARY.encode(), CANARY.encode("utf-16-be"), CANARY.lower().encode()]
    return any(form in raw for form in forms)


def _page_text(data: bytes) -> list[str]:
    doc = fitz.open(stream=data, filetype="pdf")
    return [page.get_text() for page in doc]


def _clean_pdf() -> fitz.Document:
    doc = fitz.open()
    for text in PAGE_TEXT:
        doc.new_page().insert_text((72, 72), text)
    return doc


def _canary_pdf() -> bytes:
    """A canary author name everywhere the strip must clean, and not in the text."""
    doc = _clean_pdf()
    doc.set_metadata(
        {
            "author": CANARY,
            "title": f"Draft by {CANARY}",
            "subject": CANARY,
            "keywords": CANARY,
            "creator": CANARY,
            "producer": CANARY,
        }
    )
    doc.set_xml_metadata(
        '<?xpacket begin=""?><x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:creator>{CANARY}</dc:creator></rdf:Description></rdf:RDF>"
        '</x:xmpmeta><?xpacket end="w"?>'
    )
    doc.embfile_add("notes.txt", f"written by {CANARY}".encode(), desc=CANARY)

    page = doc[0]
    note = page.add_text_annot((300, 300), "Check this paragraph")
    note.set_info(title=CANARY)
    note.update()
    attached = page.add_file_annot(
        (350, 350), f"cover letter, {CANARY}".encode(), "c.txt"
    )
    attached.set_info(title=CANARY)
    attached.update()

    # JavaScript: on open, on a page action, and in the document name tree.
    js = doc.get_new_xref()
    doc.update_object(js, f"<< /S /JavaScript /JS (app.alert\\('{CANARY}'\\)) >>")
    doc.xref_set_key(doc.pdf_catalog(), "OpenAction", f"{js} 0 R")
    page_js = doc.get_new_xref()
    doc.update_object(
        page_js, f"<< /S /JavaScript /JS (console.println\\('{CANARY}'\\)) >>"
    )
    doc.xref_set_key(doc[1].xref, "AA", f"<< /O {page_js} 0 R >>")
    names_js = doc.get_new_xref()
    doc.update_object(names_js, f"<< /S /JavaScript /JS (var who = '{CANARY}';) >>")
    doc.xref_set_key(
        doc.pdf_catalog(), "Names/JavaScript", f"<< /Names [(init) {names_js} 0 R] >>"
    )

    # A link whose action is inline JavaScript, next to an ordinary web link.
    doc[1].insert_link(
        {
            "kind": fitz.LINK_URI,
            "from": fitz.Rect(72, 100, 200, 120),
            "uri": "https://doi.org/10.1/x",
        }
    )
    js_link = doc.get_new_xref()
    doc.update_object(
        js_link,
        "<< /Type /Annot /Subtype /Link /Rect [72 200 200 220]"
        f" /A << /S /JavaScript /JS (app.alert\\('{CANARY}'\\)) >> >>",
    )
    kind, annots = doc.xref_get_key(doc[1].xref, "Annots")
    assert kind == "array"
    doc.xref_set_key(doc[1].xref, "Annots", annots[:-1] + f" {js_link} 0 R]")
    return doc.tobytes()


@pytest.fixture(scope="module")
def canary_pdf() -> bytes:
    return _canary_pdf()


# ── The fixture really carries the canary ─────────────────────────────────


def test_fixture_has_the_canary_everywhere_but_the_text(canary_pdf):
    assert _contains_canary(canary_pdf)
    assert all(CANARY not in text for text in _page_text(canary_pdf))
    kinds = {finding.split(":")[0] for finding in check_pdf(canary_pdf)}
    assert kinds == {
        "info",
        "xmp",
        "embedded file",
        "file attachment",
        "annotation author",
        "javascript",
    }


# ── Strip, then check (criterion 1) ───────────────────────────────────────


def test_strip_removes_every_trace_and_the_check_passes(canary_pdf):
    stripped = strip_pdf(canary_pdf)
    assert check_pdf(stripped) == []
    assert not _contains_canary(stripped)


def test_strip_keeps_the_page_text(canary_pdf):
    stripped = strip_pdf(canary_pdf)
    assert _page_text(stripped) == _page_text(canary_pdf)


def test_strip_keeps_ordinary_links(canary_pdf):
    doc = fitz.open(stream=strip_pdf(canary_pdf), filetype="pdf")
    assert [link.get("uri") for link in doc[1].get_links() if link.get("uri")] == [
        "https://doi.org/10.1/x"
    ]


def test_strip_keeps_annotations_that_are_not_attachments(canary_pdf):
    """Reviewers' notes stay; only who wrote them goes."""
    doc = fitz.open(stream=strip_pdf(canary_pdf), filetype="pdf")
    annots = list(doc[0].annots())
    assert [a.type[1] for a in annots] == ["Text"]
    assert annots[0].info["content"] == "Check this paragraph"
    assert annots[0].info["title"] == ""


def test_clean_pdf_passes_and_strip_is_idempotent():
    clean = _clean_pdf().tobytes()
    assert check_pdf(clean) == []
    once = strip_pdf(clean)
    assert check_pdf(once) == [] and check_pdf(strip_pdf(once)) == []
    assert _page_text(once) == _page_text(clean)


# ── Files that can't be handled raise one error type ──────────────────────


def _encrypted(user_pw: str) -> bytes:
    doc = _clean_pdf()
    return doc.tobytes(
        encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner-secret", user_pw=user_pw
    )


@pytest.mark.parametrize(
    "data",
    [
        b"%PDF-1.7\nthis is not really a pdf",
        b"\x89PNG\r\n\x1a\n not a pdf at all",
        b"",
        _encrypted(user_pw="reader-secret"),  # needs a password to open
        _encrypted(user_pw=""),  # opens without one, but is still encrypted
    ],
    ids=["corrupt", "not-a-pdf", "empty", "password", "owner-password-only"],
)
def test_unusable_files_raise_pdf_anonymize_error(data):
    with pytest.raises(PdfAnonymizeError):
        strip_pdf(data)
    with pytest.raises(PdfAnonymizeError):
        check_pdf(data)


# ── Galleys: active content only (files M2 delta 3) ───────────────────────

GALLEY_AUTHOR = "Ada Author"


def _active_pdf() -> bytes:
    """A galley with author metadata to keep, and active content to remove:
    JavaScript, an embedded file, a file attachment and Launch actions."""
    doc = _clean_pdf()
    doc.set_metadata({"author": GALLEY_AUTHOR, "title": "Published title"})
    doc.embfile_add("payload.bin", b"MZ not really")
    page = doc[0]
    page.add_file_annot((350, 350), b"attached", "a.txt")
    note = page.add_text_annot((300, 300), "Editor's note")
    note.set_info(title=GALLEY_AUTHOR)
    note.update()

    js = doc.get_new_xref()
    doc.update_object(js, "<< /S /JavaScript /JS (app.alert\\(1\\)) >>")
    doc.xref_set_key(doc.pdf_catalog(), "OpenAction", f"{js} 0 R")

    # Launch: once as a page action object, once inline on a link.
    launch = doc.get_new_xref()
    doc.update_object(launch, "<< /S /Launch /F (calc.exe) >>")
    doc.xref_set_key(doc[1].xref, "AA", f"<< /O {launch} 0 R >>")
    doc[1].insert_link(
        {
            "kind": fitz.LINK_URI,
            "from": fitz.Rect(72, 100, 200, 120),
            "uri": "https://doi.org/10.1/x",
        }
    )
    link = doc.get_new_xref()
    doc.update_object(
        link,
        "<< /Type /Annot /Subtype /Link /Rect [72 200 200 220]"
        " /A << /S /Launch /F (calc.exe) >> >>",
    )
    kind, annots = doc.xref_get_key(doc[1].xref, "Annots")
    assert kind == "array"
    doc.xref_set_key(doc[1].xref, "Annots", annots[:-1] + f" {link} 0 R]")
    return doc.tobytes()


def test_galley_fixture_has_every_kind_of_active_content():
    kinds = {finding.split(":")[0] for finding in check_active_content(_active_pdf())}
    assert kinds == {"embedded file", "file attachment", "javascript", "launch"}


def test_strip_active_content_removes_it_and_keeps_metadata_and_text():
    stripped = strip_active_content(_active_pdf())
    assert check_active_content(stripped) == []
    doc = fitz.open(stream=stripped, filetype="pdf")
    assert doc.metadata["author"] == GALLEY_AUTHOR
    assert doc.metadata["title"] == "Published title"
    assert [p.get_text().strip() for p in doc] == PAGE_TEXT
    uris = [link.get("uri") for link in doc[1].get_links()]
    assert "https://doi.org/10.1/x" in uris
    # Ordinary annotations keep their author: a galley is not blind.
    [note] = list(doc[0].annots())
    assert note.info["title"] == GALLEY_AUTHOR


def test_strip_active_content_is_idempotent():
    once = strip_active_content(_active_pdf())
    assert check_active_content(strip_active_content(once)) == []


def test_strip_pdf_also_removes_launch_actions():
    stripped = strip_pdf(_active_pdf())
    assert check_pdf(stripped) == []
    assert check_active_content(stripped) == []


@pytest.mark.parametrize("data", [b"", b"not a pdf", b"%PDF-1.4 broken"])
def test_active_content_functions_refuse_unusable_files(data):
    with pytest.raises(PdfAnonymizeError):
        strip_active_content(data)
    with pytest.raises(PdfAnonymizeError):
        check_active_content(data)
