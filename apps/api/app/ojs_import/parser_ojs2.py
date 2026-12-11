"""
The OJS 2.4 reader (tasks/ojs-import OI11, SPEC-ojs-import R1, R2): reads
OJS 2.4's native `issues` export into the same dataclasses as the OJS 3
reader, so mapping, dry run, import and check need no OJS 2 branches.
`parser.parse` hands a file here once `detect_format` has seen OJS 2's
DOCTYPE; the streaming, limits and temp files are the OJS 3 reader's.

Written from memory of OJS 2.4's DTD, not from a real export: correct it
against the pilot journal's file. As far as known, OJS 2.4 writes:

- `<issues><issue published="true"><title/><volume/><number/><year/>
  <cover/><date_published/><section><title/><article>…</article></section>`
- an article has one version (so one "publication"), names not localised
  (`firstname`, `middlename`, `lastname`), one affiliation string per
  locale, keywords as one `;`-separated `<indexing><subject>` per locale,
  the DOI in `<id type="doi">`, the license in `<permissions><license_url>`,
  and galleys as `<galley><file><embed>` (or `<href>` for a remote file);
  `<htmlgalley>` and `<supplemental_file>` aren't imported
- no ORCID iD, no citations and no internal ids. An issue's key is its
  `public_id`, else its volume, number and year; an article's is an
  `<id type="internal">` if there is one, else its `public_id`, else its
  DOI, else its place in the issue.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from xml.etree.ElementTree import Element

from app.files.types import PDF, detect_media_type
from app.ojs_import.parser import (
    Notice,
    ParsedArticle,
    ParsedAuthor,
    ParsedGalley,
    ParsedIssue,
    Texts,
    _child,
    _children,
    _id,
    _remove,
    _text,
    _texts,
)

# `<embed>` inside these goes to a temp file; elsewhere (covers, HTML
# galleys, supplementary files) its bytes are dropped as they arrive
FILE_PARENTS = ("galley",)
TRUE = ("true", "1")


class Ojs2:
    def __init__(self) -> None:
        self.issues: list[ParsedIssue] = []
        self.skipped: Counter[str] = Counter()
        self.notices: list[Notice] = []
        self.section: Texts = {}
        self.articles: list[ParsedArticle] = []
        # (place in the issue, notice): kept only if the issue is published
        self.pending: list[tuple[int, Notice]] = []

    def on_end(self, el: Element, stack: list[str]) -> None:
        local, parent = stack[-1], stack[-2] if len(stack) > 1 else None
        if local == "title" and parent == "section":
            self.section[el.get("locale") or ""] = _text(el) or ""
        elif local == "section":
            self.section = {}
            el.clear()
        elif local == "cover" and parent == "issue":
            self.skipped["issue_cover"] += 1
            el.clear()
        elif local == "article" and parent == "section":
            self.articles.append(self.article(el))
            el.clear()
        elif local == "issue":
            self.issue(el)
            el.clear()

    def issue(self, el: Element) -> None:
        articles, self.articles = self.articles, []
        notices, self.pending = self.pending, []
        if el.get("published") not in TRUE:
            self.skipped["unpublished_issue"] += 1
            self.skipped["unpublished_submission"] += len(articles)
            for a in articles:
                _remove(g.path for g in a.galleys)
            return
        volume, number, year = (
            _text(_child(el, n)) for n in ("volume", "number", "year")
        )
        public_id = el.get("public_id") or None
        key = public_id or "-".join(
            p
            for p in (
                f"v{volume}" if volume else None,
                f"n{number}" if number else None,
                year,
            )
            if p
        )
        key = key or f"issue-{len(self.issues) + 1}"
        for pos, a in enumerate(articles, 1):
            if not a.ojs_id:
                a.ojs_id = a.publication_id = f"{key}/{pos}"
        for pos, n in notices:  # the article's key may have been set just now
            n.ojs_id = articles[pos].ojs_id
            self.notices.append(n)
        self.issues.append(
            ParsedIssue(
                ojs_id=key,
                volume=volume,
                number=number,
                year=year,
                titles=_texts(el, "title", None),
                date_published=_text(_child(el, "date_published")),
                url_path=public_id,
                articles=articles,
            )
        )

    def article(self, el: Element) -> ParsedArticle:
        locale = el.get("locale")
        public_id = el.get("public_id") or None
        doi = _id(el, "doi")
        ojs_id = _id(el) or public_id or doi or ""
        permissions = _child(el, "permissions")
        indexing = _child(el, "indexing")
        keywords: dict[str, list[str]] = {}
        for s in _children(indexing, "subject") if indexing is not None else []:
            words = [w.strip() for w in (_text(s) or "").split(";") if w.strip()]
            if words:
                keywords[s.get("locale") or locale or ""] = words
        return ParsedArticle(
            ojs_id=ojs_id,
            publication_id=ojs_id,
            locale=locale,
            date_published=_text(_child(el, "date_published")),
            titles=_texts(el, "title", locale),
            prefixes={},
            subtitles={},
            abstracts=_texts(el, "abstract", locale),
            keywords=keywords,
            section=dict(self.section),
            authors=self.authors(el, locale),
            license_url=(
                _text(_child(permissions, "license_url"))
                if permissions is not None
                else None
            ),
            pages=_text(_child(el, "pages")),
            doi=doi,
            citations=[],
            galleys=self.galleys(el),
            url_path=public_id,
        )

    @staticmethod
    def authors(el: Element, locale: str | None) -> list[ParsedAuthor]:
        loc = locale or ""
        out = []
        for seq, a in enumerate(_children(el, "author")):
            given = " ".join(
                n
                for n in (_text(_child(a, "firstname")), _text(_child(a, "middlename")))
                if n
            )
            family = _text(_child(a, "lastname"))
            out.append(
                ParsedAuthor(
                    ojs_id=str(seq),
                    seq=seq,
                    given={loc: given} if given else {},
                    family={loc: family} if family else {},
                    affiliation=_texts(a, "affiliation", locale),
                    orcid=None,
                    primary_contact=a.get("primary_contact") in TRUE,
                )
            )
        return out

    def galleys(self, el: Element) -> list[ParsedGalley]:
        self.skipped["supplementary_file"] += len(_children(el, "supplemental_file"))
        for g in _children(el, "htmlgalley"):
            self.skipped["non_pdf_galley"] += 1
            label = _text(_child(g, "label")) or "HTML"
            self.notice("non_pdf_galley", f"{label} is an HTML galley; not imported.")
        out = []
        for g in _children(el, "galley"):
            label = _text(_child(g, "label")) or "PDF"
            f = _child(g, "file")
            embed = _child(f, "embed") if f is not None else None
            if embed is None or not embed.get("_path"):
                self.skipped["remote_galley"] += 1
                continue
            path = Path(embed.get("_path"))
            name = embed.get("filename") or label
            if embed.get("_bad"):
                self.notice(
                    "bad_galley", f"{name}: the embedded file isn't valid base64."
                )
                path.unlink(missing_ok=True)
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
                self.notice("non_pdf_galley", what + "; not imported.")
                path.unlink(missing_ok=True)
                continue
            out.append(
                ParsedGalley(
                    label=label,
                    locale=g.get("locale"),
                    file_name=name,
                    path=path,
                    size=int(embed.get("_size", "0")),
                )
            )
        return out

    def notice(self, kind: str, message: str) -> None:
        """For the article being read; its key is set when its issue ends."""
        self.pending.append((len(self.articles), Notice(kind, "", message)))
