"""
OJS → publishing, as data and pure functions (tasks/ojs-import OI3,
SPEC-ojs-import R2). Turns the parser's dataclasses into the fields
`publishing` takes (`IssueIn`, and `ArticleIn` without `issue_id`).

- Single values (issue title, article type, a contributor's name and
  affiliation) come from the journal's primary language when OJS has it,
  else the submission's own locale, else the first there is.
- OJS writes article titles and abstracts as HTML; here they are plain
  text. Keywords, citations, section and issue titles are plain already.
- `publishing` has no subtitle or title prefix, so they join the title the
  way OJS shows it: "Prefix Title: Subtitle".
- An ORCID iD failing its check digit is dropped and listed.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from html import unescape
from html.parser import HTMLParser

from app.identity.orcid import valid_orcid_id
from app.ojs_import.parser import (
    Notice,
    ParsedArticle,
    ParsedAuthor,
    ParsedExport,
    ParsedIssue,
    Texts,
)

# The R2 table, for the report and the docs
MAPPING: tuple[dict[str, str], ...] = (
    {
        "ojs": "issue: volume, number, year, title, date published",
        "here": "issues, status PUBLISHED",
    },
    {
        "ojs": "the current published publication of each submission",
        "here": "articles, source OJS_IMPORT, status PUBLISHED",
    },
    {
        "ojs": "title (with prefix and subtitle), abstract, keywords per locale",
        "here": "article_texts, one per language",
    },
    {
        "ojs": "authors in order: names, ORCID iD, affiliation, primary contact",
        "here": "article_contributors and their affiliations",
    },
    {"ojs": "section title", "here": "article type"},
    {"ojs": "license URL, pages, DOI", "here": "the same fields"},
    {"ojs": "citations", "here": "references, one string each"},
    {"ojs": "PDF galley", "here": "a GALLEY file of the article"},
)

# What isn't imported, by the parser's skip kind, in report order
NOT_IMPORTED: dict[str, str] = {
    "unpublished_issue": "unpublished issues",
    "unpublished_submission": "unpublished or in-progress submissions",
    "older_publication": "older publication versions",
    "non_pdf_galley": "galleys that aren't PDFs",
    "remote_galley": "galleys without a file (remote links)",
    "supplementary_file": "supplementary and other submission files",
    "issue_cover": "issue covers",
    "issue_galley": "issue galleys",
}

# OJS locale → BCP 47. Anything else keeps its shape with a hyphen.
LOCALES: dict[str, str] = {
    "ar_IQ": "ar",
    "ca_ES": "ca",
    "cs_CZ": "cs",
    "da_DK": "da",
    "de_DE": "de",
    "el_GR": "el",
    "en_GB": "en",
    "en_US": "en",
    "es_ES": "es",
    "fa_IR": "fa",
    "fi_FI": "fi",
    "fr_CA": "fr-CA",
    "fr_FR": "fr",
    "hr_HR": "hr",
    "hu_HU": "hu",
    "id_ID": "id",
    "it_IT": "it",
    "ja_JP": "ja",
    "ko_KR": "ko",
    "ms_MY": "ms",
    "nb_NO": "nb",
    "nl_NL": "nl",
    "pl_PL": "pl",
    "pt_BR": "pt-BR",
    "pt_PT": "pt",
    "ro_RO": "ro",
    "ru_RU": "ru",
    "sr_RS@cyrillic": "sr-Cyrl-RS",
    "sr_RS@latin": "sr-Latn-RS",
    "sv_SE": "sv",
    "th_TH": "th",
    "tr_TR": "tr",
    "uk_UA": "uk",
    "vi_VN": "vi",
    "zh_CN": "zh-Hans",
    "zh_TW": "zh-Hant",
}

_ORCID = re.compile(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]")
_RANGE = re.compile(r"(?:pp?\.\s*)?(\w+)\s*[-–—]\s*(\w+)")


def to_language(locale: str) -> str:
    return LOCALES.get(locale, locale.replace("_", "-"))


@dataclass
class MappedIssue:
    fields: dict  # IssueIn
    published_at: date | None
    notices: list[Notice] = field(default_factory=list)


@dataclass
class MappedArticle:
    fields: dict  # ArticleIn without issue_id
    published_at: date | None
    notices: list[Notice] = field(default_factory=list)


# ── Text ──────────────────────────────────────────────────────────────────


class _Text(HTMLParser):
    BLOCK = {
        "p",
        "div",
        "li",
        "ul",
        "ol",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "blockquote",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []

    def handle_starttag(self, tag, attrs=None):
        if tag == "br":
            self.out.append("\n")
        elif tag in self.BLOCK:
            self.out.append("\n\n")

    handle_endtag = handle_starttag

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag)  # <br/> once, not twice

    def handle_data(self, data):
        self.out.append(data)


def plain(value: str | None) -> str | None:
    """OJS's HTML as plain text: paragraphs as blank lines, no tags."""
    if not value:
        return None
    if "<" not in value:
        text = unescape(value)
    else:
        p = _Text()
        p.feed(value)
        p.close()
        text = "".join(p.out)
    lines = [" ".join(line.split()) for line in text.split("\n")]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return text or None


def _squash(value: str | None) -> str | None:
    """Plain-text fields (keywords, citations, names of things): whitespace only."""
    return " ".join(value.split()) or None if value else None


def _order(locales, primary: str | None, own: str | None) -> list[str]:
    """Locales with the journal's primary language first, then the submission's."""
    locales = list(locales)

    def rank(loc: str) -> tuple[int, int]:
        lang = to_language(loc)
        first = 0 if primary and lang == primary else 1 if loc == own else 2
        return first, locales.index(loc)

    return sorted(locales, key=rank)


def _pick(texts: Texts, primary: str | None, own: str | None) -> str | None:
    for loc in _order(texts, primary, own):
        if texts[loc]:
            return texts[loc]
    return None


# ── Issues ────────────────────────────────────────────────────────────────


def _date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value[:10]) if value else None
    except ValueError:
        return None


def map_issue(issue: ParsedIssue, primary: str | None) -> MappedIssue:
    notices = []
    volume = None
    if issue.volume:
        if issue.volume.isdigit():
            volume = int(issue.volume)
        else:
            notices.append(
                Notice(
                    "volume_not_a_number",
                    issue.ojs_id,
                    f"Volume {issue.volume!r} isn't a number; imported without one.",
                )
            )
    published = _date(issue.date_published)
    year = int(issue.year) if issue.year and issue.year.isdigit() else None
    return MappedIssue(
        fields={
            "volume": volume,
            "number": issue.number,
            "year": year or (published.year if published else None),
            "title": _squash(_pick(issue.titles, primary, None)),
            "cover_date": None,
        },
        published_at=published,
        notices=notices,
    )


# ── Articles ──────────────────────────────────────────────────────────────


def _title(a: ParsedArticle, loc: str) -> str | None:
    title = plain(a.titles.get(loc))
    if not title:
        return None
    prefix, subtitle = plain(a.prefixes.get(loc)), plain(a.subtitles.get(loc))
    if prefix:
        title = f"{prefix} {title}"
    return f"{title}: {subtitle}" if subtitle else title


def _texts(a: ParsedArticle, primary: str | None) -> list[dict]:
    locales = dict.fromkeys([*a.titles, *a.abstracts, *a.keywords])
    out: dict[str, dict] = {}
    for loc in _order(locales, primary, a.locale):
        lang = to_language(loc)
        if lang in out:  # en_US and en_GB both become en: the first wins
            continue
        out[lang] = {
            "language": lang,
            "title": _title(a, loc),
            "abstract": plain(a.abstracts.get(loc)),
            "keywords": [k for k in (_squash(w) for w in a.keywords.get(loc, [])) if k],
        }
    return list(out.values())


def _contributor(
    author: ParsedAuthor, a: ParsedArticle, primary: str | None, notices: list[Notice]
) -> dict:
    given = _pick(author.given, primary, a.locale)
    family = _pick(author.family, primary, a.locale)
    orcid = None
    if author.orcid:
        found = _ORCID.search(author.orcid)
        if found and valid_orcid_id(found.group()):
            orcid = found.group()
        else:
            notices.append(
                Notice(
                    "orcid_dropped",
                    a.ojs_id,
                    f"{given or ''} {family or ''}".strip()
                    + f": ORCID iD {author.orcid} fails its check and was left out.",
                )
            )
    affiliation = _pick(author.affiliation, primary, a.locale)
    return {
        "given_name": given,
        "family_name": family,
        "display_name": " ".join(n for n in (given, family) if n) or "Unknown",
        "orcid_ref": orcid,
        "credit_roles": [],
        "is_corresponding": author.primary_contact,
        "affiliations": [{"name": affiliation, "ror_id": None}] if affiliation else [],
    }


def _pages(pages: str | None) -> tuple[str | None, str | None, str | None]:
    """(first_page, last_page, article_number)."""
    if not pages:
        return None, None, None
    pages = pages.strip()
    if m := _RANGE.fullmatch(pages):
        return m.group(1), m.group(2), None
    if pages.isdigit():
        return pages, None, None
    return None, None, pages


def map_article(a: ParsedArticle, primary: str | None) -> MappedArticle:
    notices: list[Notice] = []
    first, last, number = _pages(a.pages)
    return MappedArticle(
        fields={
            "texts": _texts(a, primary),
            "contributors": [_contributor(x, a, primary, notices) for x in a.authors],
            "references": [r for r in (_squash(c) for c in a.citations) if r],
            "license_url": a.license_url,
            "article_type": _squash(_pick(a.section, primary, a.locale)),
            "doi": a.doi,
            "first_page": first,
            "last_page": last,
            "article_number": number,
        },
        published_at=_date(a.date_published),
        notices=notices,
    )


def not_imported(export: ParsedExport) -> Counter[str]:
    """Every R2 kind, in report order, with how many were left out."""
    return Counter({kind: export.skipped.get(kind, 0) for kind in NOT_IMPORTED})
