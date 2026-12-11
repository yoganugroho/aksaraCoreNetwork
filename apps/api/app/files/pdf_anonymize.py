"""
PDF strip and check for double-blind review copies (SPEC-files R4, steps 1-2)
and for galleys (files M2 delta 3).

Pure functions on bytes, no database or storage. strip_pdf rewrites a PDF
without the Info dictionary, XMP metadata, embedded and attached files,
JavaScript, Launch actions and annotation author names, keeping the page text.
check_pdf reopens a PDF and lists whatever of those is left; an empty list is
a pass. strip_active_content and check_active_content do the same for the
active content only (files, JavaScript, Launch), keeping the metadata, since a
published galley is not blind.
Anything that can't be opened, is encrypted or has no pages raises
PdfAnonymizeError, which the review-copy task records as FAILED.

The page text is never edited (domain-model decision 2): identity in the
text is the scan's job (F5), and the editor decides.
"""

from __future__ import annotations

import fitz

# Document.metadata keys that describe the file format, not its authors
_FORMAT_KEYS = frozenset({"format", "encryption"})


class PdfAnonymizeError(Exception):
    """The PDF can't be opened, is encrypted, or has no pages."""


def _open(data: bytes) -> fitz.Document:
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:  # MuPDF raises several types for bad input
        raise PdfAnonymizeError("The file is not a readable PDF.") from exc
    if not doc.is_pdf:  # MuPDF opens images too, whatever the hint
        doc.close()
        raise PdfAnonymizeError("The file is not a PDF.")
    if doc.needs_pass or doc.is_encrypted or doc.metadata.get("encryption"):
        raise PdfAnonymizeError("The PDF is encrypted.")
    if doc.page_count == 0:
        raise PdfAnonymizeError("The PDF has no pages.")
    return doc


def _drop(doc: fitz.Document, xref: int, key: str) -> None:
    """Set key to null if it is there; setting an absent path would create it."""
    if doc.xref_get_key(xref, key)[0] != "null":
        doc.xref_set_key(xref, key, "null")


def _is_javascript_action(doc: fitz.Document, xref: int) -> bool:
    return doc.xref_get_key(xref, "S") == ("name", "/JavaScript")


def _has_inline_javascript(doc: fitz.Document, xref: int) -> bool:
    """An object (e.g. a link) whose /A action is written inline as JavaScript."""
    return doc.xref_get_key(xref, "A/S") == ("name", "/JavaScript")


def _is_launch_action(doc: fitz.Document, xref: int) -> bool:
    """An action that starts a program or opens a local file."""
    return doc.xref_get_key(xref, "S") == ("name", "/Launch")


def _has_inline_launch(doc: fitz.Document, xref: int) -> bool:
    return doc.xref_get_key(xref, "A/S") == ("name", "/Launch")


def _annotations(doc: fitz.Document):
    for page in doc:
        for annot in page.annots():
            yield page, annot


def _rewrite(data: bytes, *steps) -> bytes:
    """Open, apply each step to the document, and write a full new file."""
    doc = _open(data)
    try:
        for step in steps:
            step(doc)
        # A full rewrite (never incremental) with unreferenced objects
        # dropped, so nothing removed stays in the file.
        return doc.tobytes(garbage=4, deflate=True, clean=True)
    except PdfAnonymizeError:
        raise
    except Exception as exc:
        raise PdfAnonymizeError("The PDF could not be rewritten.") from exc
    finally:
        doc.close()


def _scrub(doc: fitz.Document, **on: bool) -> None:
    """doc.scrub with every option off except those named. Links, form
    values, hidden text and the page content streams are left as they are,
    so the text doesn't change. attached_files and reset_responses stay
    False: both crash in PyMuPDF 1.24.11; file-attachment annotations are
    deleted by hand instead."""
    options = dict.fromkeys(
        (
            "attached_files",
            "clean_pages",
            "embedded_files",
            "hidden_text",
            "javascript",
            "metadata",
            "redactions",
            "remove_links",
            "reset_fields",
            "reset_responses",
            "thumbnails",
            "xml_metadata",
        ),
        False,
    )
    options.update(on)
    doc.scrub(**options)


def _remove_active_content(doc: fitz.Document) -> None:
    """Embedded and attached files, JavaScript and Launch actions."""
    for page in doc:
        for annot in list(page.annots()):
            if annot.type[0] == fitz.PDF_ANNOT_FILE_ATTACHMENT:
                page.delete_annot(annot)
    _scrub(doc, embedded_files=True, javascript=True)
    catalog = doc.pdf_catalog()
    for key in ("OpenAction", "Names/JavaScript", "Names/EmbeddedFiles"):
        _drop(doc, catalog, key)
    for xref in range(1, doc.xref_length()):
        if _is_javascript_action(doc, xref) or _is_launch_action(doc, xref):
            doc.update_object(xref, "<<>>")  # e.g. a link's action
        if _has_inline_javascript(doc, xref) or _has_inline_launch(doc, xref):
            doc.xref_set_key(xref, "A", "null")
        for key in ("AA", "JS"):
            _drop(doc, xref, key)


def _remove_identity(doc: fitz.Document) -> None:
    """Info, XMP, thumbnails and annotation author names."""
    for page in doc:
        for annot in page.annots():
            # set_info ignores an empty title, so drop the key itself,
            # on the annotation and on its popup.
            for xref in (annot.xref, annot.popup_xref):
                if xref:
                    _drop(doc, xref, "T")
    _scrub(doc, metadata=True, thumbnails=True, xml_metadata=True)
    doc.set_metadata({})


def strip_pdf(data: bytes) -> bytes:
    """A copy without metadata, attachments, JavaScript, Launch actions or
    annotation authors."""
    return _rewrite(data, _remove_active_content, _remove_identity)


def strip_active_content(data: bytes) -> bytes:
    """A copy without attachments, JavaScript or Launch actions; metadata and
    annotation authors are kept (a galley, files M2 delta 3)."""
    return _rewrite(data, _remove_active_content)


def _active_content_left(doc: fitz.Document) -> list[str]:
    found = [f"embedded file: {name}" for name in doc.embfile_names()]
    for page, annot in _annotations(doc):
        if annot.type[0] == fitz.PDF_ANNOT_FILE_ATTACHMENT:
            found.append(f"file attachment: page {page.number + 1}")
    if doc.xref_get_key(doc.pdf_catalog(), "Names/JavaScript")[0] != "null":
        found.append("javascript: document name tree")
    for xref in range(1, doc.xref_length()):
        if (
            _is_javascript_action(doc, xref)
            or _has_inline_javascript(doc, xref)
            or doc.xref_get_key(xref, "JS")[0] != "null"
        ):
            found.append(f"javascript: object {xref}")
        if _is_launch_action(doc, xref) or _has_inline_launch(doc, xref):
            found.append(f"launch: object {xref}")
    return found


def check_active_content(data: bytes) -> list[str]:
    """What is left that strip_active_content removes. Empty = pass."""
    doc = _open(data)
    try:
        return _active_content_left(doc)
    finally:
        doc.close()


def check_pdf(data: bytes) -> list[str]:
    """What is left that strip_pdf removes, as "<kind>: <where>". Empty = pass."""
    doc = _open(data)
    try:
        found = [
            f"info: {key}"
            for key, value in doc.metadata.items()
            if key not in _FORMAT_KEYS and value
        ]
        if (doc.get_xml_metadata() or "").strip():
            found.append("xmp: document")
        for page, annot in _annotations(doc):
            if annot.info.get("title"):
                found.append(f"annotation author: page {page.number + 1}")
        return found + _active_content_left(doc)
    finally:
        doc.close()
