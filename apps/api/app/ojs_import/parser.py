"""
Safe streaming parse of an OJS native XML `issues` export (tasks/ojs-import
OI2, SPEC-ojs-import R1, R2, R7). No database.

    with parse(path) as export:
        for issue in export.issues: ...

1. `detect_format` reads the prolog as text, before any XML parser sees the
   file: OJS 3 by its root element and namespace, OJS 2 by PKP's native
   DOCTYPE (an external id, no internal subset, never fetched). Any other
   DOCTYPE is refused, so no entity can be declared.
2. The OJS 3 body is read with defusedxml's parser (DTDs, entities and
   external references refused again; for OJS 2 its DOCTYPE is let through
   and its DTD never read, see parser_ojs2) and a streaming target: base64 in
   `<embed>` goes straight to a temp file in small chunks, everything else
   is built per `<article>`, turned into a dataclass and cleared.
3. The temp files live in one directory that `parse` removes when the block
   ends, failed or not.

OJS 3 exports carry no version number; the version is read from their
shape: no `<publication>` means 3.1 or earlier (refused), galley bytes in
`<revision>` mean 3.2, in `<file>` 3.3 or 3.4 (the two look the same here).
"""

from __future__ import annotations

import base64
import binascii
import re
import shutil
import tempfile
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO
from xml.etree.ElementTree import Element, ParseError, TreeBuilder

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import DefusedXMLParser

from app.files.types import PDF, detect_media_type

NS = "http://pkp.sfu.ca"
OJS2_PUBLIC_ID = "-//PKP//OJS Articles and Issues XML//EN"
_OJS2_SYSTEM_ID = re.compile(
    r"(?:https?://pkp\.sfu\.ca/ojs/dtds/(?P<version>\d+(?:\.\d+)*)/)?native\.dtd"
)
PUBLISHED = "3"  # STATUS_PUBLISHED for submissions and publications

MAX_DEPTH = 64
MAX_ELEMENTS = 20_000_000
PROLOG_BYTES = 64 * 1024
READ_CHUNK = 64 * 1024


class OjsParseError(Exception):
    """The export can't be read; the message is for the manager."""


# ── Parsed objects ────────────────────────────────────────────────────────

# Localised text: OJS locale (`en_US`, or `en` from 3.4) → value
Texts = dict[str, str]


@dataclass
class ParsedAuthor:
    ojs_id: str
    seq: int
    given: Texts
    family: Texts
    affiliation: Texts  # one string per locale, as OJS has it
    orcid: str | None  # as written in the export (often a URL)
    primary_contact: bool


@dataclass
class ParsedGalley:
    label: str
    locale: str | None
    file_name: str
    path: Path  # decoded PDF in the run's temp directory
    size: int


@dataclass
class ParsedArticle:
    ojs_id: str  # the submission id
    publication_id: str
    locale: str | None
    date_published: str | None
    titles: Texts
    prefixes: Texts
    subtitles: Texts
    abstracts: Texts
    keywords: dict[str, list[str]]
    section: Texts  # the section title, for the article type
    authors: list[ParsedAuthor]
    license_url: str | None
    pages: str | None
    doi: str | None
    citations: list[str]
    galleys: list[ParsedGalley]
    url_path: str | None


@dataclass
class ParsedIssue:
    ojs_id: str
    volume: str | None
    number: str | None
    year: str | None
    titles: Texts
    date_published: str | None
    url_path: str | None
    articles: list[ParsedArticle] = field(default_factory=list)


@dataclass
class Notice:
    """Something the report should show for one OJS object."""

    kind: str  # e.g. "non_pdf_galley"
    ojs_id: str  # the submission id
    message: str


@dataclass
class ParsedExport:
    format: str  # "ojs3" or "ojs2"
    version: str  # "3.2", "3.3–3.4", or OJS 2's from its DTD ("2.4.8")
    issues: list[ParsedIssue]
    skipped: Counter[str]  # what wasn't imported, by kind (R2)
    notices: list[Notice]


@dataclass(frozen=True)
class Detected:
    format: str  # "ojs3" or "ojs2"
    version: str | None  # OJS 2: from the DTD's system id, when it has one


# ── Step 1: the prolog ────────────────────────────────────────────────────

_DOCTYPE = re.compile(
    r"<!DOCTYPE\s+(?P<name>[^\s>\[]+)\s*"
    r"(?:(?:PUBLIC\s+(?P<q1>[\"'])(?P<public>.*?)(?P=q1)\s+"
    r"|SYSTEM\s+)(?P<q2>[\"'])(?P<system>.*?)(?P=q2)\s*)?"
    r"(?P<rest>[\[>])",
    re.S,
)
_ROOT = re.compile(r"<(?P<name>[^\s/>!?]+)(?P<attrs>[^>]*)>", re.S)
_XMLNS = re.compile(r"\sxmlns\s*=\s*([\"'])(.*?)\1")
_ENCODING = re.compile(r"encoding\s*=\s*[\"']([^\"']+)[\"']")


def detect_format(path: Path) -> Detected:
    """Decide the format from the prolog, read as text. Opens nothing else."""
    with open(path, "rb") as f:
        head = f.read(PROLOG_BYTES)
    if head.startswith(b"\xef\xbb\xbf"):
        head = head[3:]
    text = head.decode("utf-8", errors="replace")
    pos, doctype = 0, None
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if text.startswith("<?", pos):
            end = text.find("?>", pos)
            if end < 0:
                break
            decl = text[pos : end + 2]
            enc = _ENCODING.search(decl) if decl.startswith("<?xml ") else None
            if enc and enc.group(1).lower() not in ("utf-8", "utf8"):
                raise OjsParseError(
                    f"The export is encoded as {enc.group(1)}; OJS writes UTF-8."
                )
            pos = end + 2
        elif text.startswith("<!--", pos):
            end = text.find("-->", pos)
            if end < 0:
                break
            pos = end + 3
        elif text.startswith("<!DOCTYPE", pos):
            if doctype is not None:
                raise OjsParseError("The export has two DOCTYPEs.")
            doctype = _DOCTYPE.match(text, pos)
            if doctype is None:
                raise OjsParseError("The export's DOCTYPE can't be read.")
            if doctype["rest"] == "[":
                raise OjsParseError(
                    "The export declares its own DTD or entities, which aren't"
                    " allowed in an import."
                )
            pos = doctype.end()
        elif text.startswith("<", pos):
            root = _ROOT.match(text, pos)
            if root is None:
                break
            return _decide(doctype, root)
        else:
            break
    raise OjsParseError("This isn't an XML file, or its start can't be read.")


def _decide(doctype: re.Match | None, root: re.Match) -> Detected:
    name = root["name"].rsplit(":", 1)[-1]
    if name not in ("issues", "issue"):
        raise OjsParseError(
            f"The export's root element is <{root['name']}>; export issues"
            " (not articles or users) with OJS's Native XML plugin."
        )
    if doctype is None:
        xmlns = _XMLNS.search(root["attrs"])
        if xmlns is None or xmlns.group(2) != NS:
            raise OjsParseError(
                "This doesn't look like an OJS native export (no PKP namespace"
                " on the root element)."
            )
        return Detected("ojs3", None)
    public, system = doctype["public"], doctype["system"]
    match = _OJS2_SYSTEM_ID.fullmatch(system or "")
    if match is None or public not in (None, OJS2_PUBLIC_ID):
        raise OjsParseError(
            "The export has a DOCTYPE other than OJS 2's native one"
            f" ({public or system or doctype['name']}); it isn't read."
        )
    version = match["version"] if match else None
    if version and tuple(int(p) for p in version.split(".")[:2]) < (2, 4):
        raise OjsParseError(
            f"This is an OJS {version} export; OJS 2.4 or later is needed."
        )
    return Detected("ojs2", version)


# ── Step 2: the streaming read ────────────────────────────────────────────


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class _Embed:
    """Decodes base64 arriving in pieces into a file, four characters at a time."""

    def __init__(self, out: IO[bytes] | None):
        self.out, self.rest, self.size, self.bad = out, "", 0, False

    def write(self, text: str) -> None:
        if self.bad:
            return
        text = self.rest + "".join(text.split())
        cut = len(text) - len(text) % 4
        self.rest = text[cut:]
        self._decode(text[:cut])

    def close(self) -> None:
        if self.rest and not self.bad:
            self._decode(self.rest + "=" * (-len(self.rest) % 4))
        if self.out:
            self.out.close()

    def _decode(self, text: str) -> None:
        if not text:
            return
        try:
            data = base64.b64decode(text, validate=True)
        except binascii.Error:
            self.bad = True
            return
        self.size += len(data)
        if self.out:
            self.out.write(data)


class _Target:
    """Builds elements like TreeBuilder, except `<embed>` text, which goes to a
    file (inside one of `file_parents`) or nowhere (covers and the like). Calls
    `on_end` for every closed element, which may clear it."""

    def __init__(self, tmp: Path, on_end, file_parents: tuple[str, ...]):
        self.tree = TreeBuilder()
        self.tmp, self.on_end, self.file_parents = tmp, on_end, file_parents
        self.stack: list[str] = []
        self.count = 0
        self.embed: _Embed | None = None
        self.embed_path: Path | None = None
        self.files = 0

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        local = _local(tag)
        self.stack.append(local)
        self.count += 1
        if len(self.stack) > MAX_DEPTH:
            raise OjsParseError(
                f"The export nests elements more than {MAX_DEPTH} deep."
            )
        if self.count > MAX_ELEMENTS:
            raise OjsParseError(f"The export has more than {MAX_ELEMENTS:,} elements.")
        if local == "embed":
            out = None
            if any(p in self.stack for p in self.file_parents):
                self.files += 1
                self.embed_path = self.tmp / f"file-{self.files}"
                out = self.embed_path.open("wb")
            self.embed = _Embed(out)
        self.tree.start(tag, attrs)

    def data(self, text: str) -> None:
        if self.embed is not None:
            self.embed.write(text)
        else:
            self.tree.data(text)

    def end(self, tag: str) -> Element:
        el = self.tree.end(tag)
        if self.embed is not None:
            self.embed.close()
            if self.embed_path is not None:
                el.set("_path", str(self.embed_path))
                el.set("_size", str(self.embed.size))
                if self.embed.bad:
                    el.set("_bad", "1")
            self.embed, self.embed_path = None, None
        self.on_end(el, self.stack)
        self.stack.pop()
        return el

    def close(self) -> Element:
        return self.tree.close()


def _stream(
    path: Path,
    tmp: Path,
    on_end,
    file_parents: tuple[str, ...] = ("submission_file",),
    allow_doctype: bool = False,
) -> None:
    """`allow_doctype` only for OJS 2, whose DOCTYPE `detect_format` has
    checked: an external id, no internal subset. Its DTD is never read."""
    parser = DefusedXMLParser(
        target=_Target(tmp, on_end, file_parents),
        forbid_dtd=not allow_doctype,
        forbid_entities=True,
        forbid_external=True,
    )
    try:
        with open(path, "rb") as f:
            while chunk := f.read(READ_CHUNK):
                parser.feed(chunk)
        parser.close()
    except DefusedXmlException as exc:
        raise OjsParseError(
            "The export declares a DTD, entities or external references,"
            f" which aren't allowed in an import ({type(exc).__name__})."
        )
    except ParseError as exc:
        raise OjsParseError(f"The export isn't well-formed XML: {exc}.")


# ── OJS 3 elements → dataclasses ──────────────────────────────────────────


def _children(el: Element, name: str) -> list[Element]:
    return [c for c in el if _local(c.tag) == name]


def _child(el: Element, name: str) -> Element | None:
    found = _children(el, name)
    return found[0] if found else None


def _text(el: Element | None) -> str | None:
    if el is None or el.text is None:
        return None
    return el.text.strip() or None


def _texts(el: Element, name: str, default: str | None) -> Texts:
    out: Texts = {}
    for c in _children(el, name):
        value = _text(c)
        if value is not None:
            out[c.get("locale") or default or ""] = value
    return out


def _id(el: Element, kind: str = "internal") -> str | None:
    for c in _children(el, "id") + _children(el, "pub-id"):
        if c.get("type") == kind:
            return _text(c)
    return None


class _Ojs3:
    def __init__(self) -> None:
        self.issues: list[ParsedIssue] = []
        self.skipped: Counter[str] = Counter()
        self.notices: list[Notice] = []
        self.version: str | None = None
        self.sections: dict[str, Texts] = {}
        self.articles: list[ParsedArticle] = []
        self.unpublished_in_issue = 0

    def on_end(self, el: Element, stack: list[str]) -> None:
        local = stack[-1]
        if local == "sections":
            self.sections = {
                s.get("ref", ""): _texts(s, "title", None)
                for s in _children(el, "section")
            }
        elif local == "covers":
            self.skipped["issue_cover"] += len(_children(el, "cover"))
            el.clear()
        elif local == "issue_galleys":
            self.skipped["issue_galley"] += len(_children(el, "issue_galley"))
            el.clear()
        elif local == "article" and "articles" in stack:
            article = self.article(el)
            if article is not None:
                self.articles.append(article)
            el.clear()
        elif local == "issue":
            self.issue(el)
            el.clear()

    def issue(self, el: Element) -> None:
        articles, self.articles = self.articles, []
        self.sections = {}
        ojs_id = _id(el) or ""
        if el.get("published") != "1":
            self.skipped["unpublished_issue"] += 1
            self.skipped["unpublished_submission"] += len(articles)
            for a in articles:
                _remove(g.path for g in a.galleys)
            return
        ident = _child(el, "issue_identification")
        get = (lambda n: _text(_child(ident, n))) if ident is not None else None
        self.issues.append(
            ParsedIssue(
                ojs_id=ojs_id,
                volume=get("volume") if get else None,
                number=get("number") if get else None,
                year=get("year") if get else None,
                titles=_texts(ident, "title", None) if ident is not None else {},
                date_published=_text(_child(el, "date_published")),
                url_path=el.get("url_path") or None,
                articles=articles,
            )
        )

    def article(self, el: Element) -> ParsedArticle | None:
        ojs_id = _id(el) or ""
        files = {f.get("id", ""): f for f in _children(el, "submission_file")}
        self.read_version(el, files)
        pubs = [p for p in _children(el, "publication") if p.get("status") == PUBLISHED]
        if el.get("status") != PUBLISHED or not pubs:
            self.skipped["unpublished_submission"] += 1
            _remove(_file_path(f) for f in files.values())
            return None
        current = el.get("current_publication_id")
        pub = next(
            (p for p in pubs if _id(p) == current),
            max(pubs, key=lambda p: int(p.get("version") or 0)),
        )
        self.skipped["older_publication"] += len(_children(el, "publication")) - 1
        galleys = self.galleys(ojs_id, pub, files)
        used = {g.path for g in galleys}
        for f in files.values():
            p = _file_path(f)
            if p is not None and p not in used:
                p.unlink(missing_ok=True)
        locale = pub.get("locale") or el.get("locale")
        return ParsedArticle(
            ojs_id=ojs_id,
            publication_id=_id(pub) or "",
            locale=locale,
            date_published=pub.get("date_published") or None,
            titles=_texts(pub, "title", locale),
            prefixes=_texts(pub, "prefix", locale),
            subtitles=_texts(pub, "subtitle", locale),
            abstracts=_texts(pub, "abstract", locale),
            keywords={
                k.get("locale") or locale or "": [
                    v for v in (_text(w) for w in _children(k, "keyword")) if v
                ]
                for k in _children(pub, "keywords")
            },
            section=self.sections.get(pub.get("section_ref", ""), {}),
            authors=self.authors(pub, locale),
            license_url=_text(_child(pub, "licenseUrl")),
            pages=_text(_child(pub, "pages")),
            doi=_id(pub, "doi"),
            citations=[
                v
                for c in _children(pub, "citations")
                for v in (_text(x) for x in _children(c, "citation"))
                if v
            ],
            galleys=galleys,
            url_path=pub.get("url_path") or None,
        )

    def read_version(self, el: Element, files: dict[str, Element]) -> None:
        if not _children(el, "publication"):
            raise OjsParseError(
                "This is an OJS 3.1 or earlier export (articles have no"
                " publications); OJS 3.2, 3.3 or 3.4 is needed."
            )
        for f in files.values():
            if _child(f, "revision") is not None:
                found = "3.2"
            elif _child(f, "file") is not None:
                found = "3.3–3.4"
            else:
                continue
            if self.version and self.version != found:
                raise OjsParseError(
                    f"The export mixes OJS {self.version} and {found} file entries."
                )
            self.version = found

    def galleys(
        self, ojs_id: str, pub: Element, files: dict[str, Element]
    ) -> list[ParsedGalley]:
        out = []
        for g in _children(pub, "article_galley"):
            label = _text(_child(g, "name")) or "PDF"
            ref = _child(g, "submission_file_ref")
            f = files.get(ref.get("id", "")) if ref is not None else None
            path = _file_path(f) if f is not None else None
            if path is None:
                self.skipped["remote_galley"] += 1
                continue
            name = _file_name(f) or path.name
            holder = _embed_holder(f)
            if holder.get("_bad"):
                self.notices.append(
                    Notice(
                        "bad_galley",
                        ojs_id,
                        f"{name}: the embedded file isn't valid base64.",
                    )
                )
                continue
            with open(path, "rb") as fh:
                media_type = detect_media_type(fh.read(8192))
            if media_type != PDF:
                self.skipped["non_pdf_galley"] += 1
                what = (
                    f"{name} is named .pdf but is {media_type}"
                    if name.lower().endswith(".pdf")
                    else f"{name} is {media_type}, not a PDF"
                )
                self.notices.append(
                    Notice("non_pdf_galley", ojs_id, what + "; not imported.")
                )
                continue
            out.append(
                ParsedGalley(
                    label=label,
                    locale=g.get("locale"),
                    file_name=name,
                    path=path,
                    size=int(holder.get("_size", "0")),
                )
            )
        referenced = {
            r.get("id")
            for g in _children(pub, "article_galley")
            for r in _children(g, "submission_file_ref")
        }
        self.skipped["supplementary_file"] += sum(
            1 for k in files if k not in referenced
        )
        return out

    @staticmethod
    def authors(pub: Element, locale: str | None) -> list[ParsedAuthor]:
        primary = pub.get("primary_contact_id")
        group = _child(pub, "authors")
        if group is None:
            return []
        out = [
            ParsedAuthor(
                ojs_id=a.get("id", ""),
                seq=int(a.get("seq") or 0),
                given=_texts(a, "givenname", locale),
                family=_texts(a, "familyname", locale),
                affiliation=_texts(a, "affiliation", locale),
                orcid=_text(_child(a, "orcid")),
                primary_contact=bool(primary) and a.get("id") == primary,
            )
            for a in _children(group, "author")
        ]
        return sorted(out, key=lambda a: a.seq)


def _embed_holder(f: Element) -> Element:
    """The element carrying `<embed>`: `<file>` (3.3–3.4) or `<revision>` (3.2)."""
    for name in ("file", "revision"):
        holder = _child(f, name)
        if holder is not None:
            embed = _child(holder, "embed")
            return embed if embed is not None else holder
    embed = _child(f, "embed")
    return embed if embed is not None else f


def _file_path(f: Element) -> Path | None:
    value = _embed_holder(f).get("_path")
    return Path(value) if value else None


def _file_name(f: Element) -> str | None:
    holder = _child(f, "revision")
    return _text(_child(f, "name")) or (
        _text(_child(holder, "name")) if holder is not None else None
    )


def _remove(paths) -> None:
    for p in paths:
        if p is not None:
            p.unlink(missing_ok=True)


# ── Entry point ───────────────────────────────────────────────────────────


@contextmanager
def parse(path: Path) -> Iterator[ParsedExport]:
    """Parse an export. Galley files stay on disk until the block ends."""
    from app.ojs_import import parser_ojs2

    detected = detect_format(Path(path))
    tmp = Path(tempfile.mkdtemp(prefix="ojs-import-"))
    try:
        if detected.format == "ojs2":
            reader = parser_ojs2.Ojs2()
            _stream(
                Path(path),
                tmp,
                reader.on_end,
                parser_ojs2.FILE_PARENTS,
                allow_doctype=True,
            )
            version = detected.version or "2.4"
        else:
            reader = _Ojs3()
            _stream(Path(path), tmp, reader.on_end)
            version = reader.version or "3.2–3.4"
        yield ParsedExport(
            format=detected.format,
            version=version,
            issues=reader.issues,
            skipped=reader.skipped,
            notices=reader.notices,
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
