"""
JATS front matter for a published article (task X15): `<article><front>`
with journal meta and article meta, JATS Publishing 1.4. No body: full-text
JATS from PDFs is out of scope (plan, Architecture decisions).

`build` is pure and takes the public article from `publishing.public.article`,
so only what the public page shows goes out. JATS elements have no
namespace; in OAI-PMH, whose schema only takes namespaced metadata, the same
element carries NAMESPACE as its default namespace (OJS does the same).
"""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from typing import Any

from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.publishing import public
from app.submissions.service import problem

DTD_VERSION = "1.4"
NAMESPACE = "https://jats.nlm.nih.gov/publishing/1.4/"
SCHEMA = "https://jats.nlm.nih.gov/publishing/1.4/xsd/JATS-journalpublishing1-4.xsd"
_XLINK = "http://www.w3.org/1999/xlink"
_ALI = "http://www.niso.org/schemas/ali/1.0/"
_LANG = "xml:lang"


def _sub(
    parent: ET.Element, tag: str, text: str | None = None, **attrs: str
) -> ET.Element:
    """Attribute names from keywords: `pub_id_type` → `pub-id-type`,
    `xml__lang` → `xml:lang`."""
    el = ET.SubElement(
        parent,
        tag,
        {k.replace("__", ":").replace("_", "-"): v for k, v in attrs.items()},
    )
    el.text = text
    return el


def _journal_meta(front: ET.Element, journal: dict[str, Any]) -> None:
    meta = _sub(front, "journal-meta")
    _sub(meta, "journal-id", journal["short_name"], journal_id_type="publisher-id")
    _sub(_sub(meta, "journal-title-group"), "journal-title", journal["name"])
    if journal.get("issn_print"):
        _sub(meta, "issn", journal["issn_print"], publication_format="print")
    if journal.get("issn_online"):
        _sub(meta, "issn", journal["issn_online"], publication_format="electronic")
    if journal.get("publisher"):
        _sub(_sub(meta, "publisher"), "publisher-name", journal["publisher"])


def _contributors(meta: ET.Element, people: list[dict[str, Any]]) -> None:
    if not people:
        return
    group = _sub(meta, "contrib-group")
    affiliations: dict[tuple[str, str | None], str] = {}
    for person in people:
        contrib = _sub(group, "contrib", contrib_type="author")
        if person.get("is_corresponding"):
            contrib.set("corresp", "yes")
        if person.get("orcid"):
            verified = "true" if person.get("orcid_verified") else "false"
            _sub(
                contrib,
                "contrib-id",
                person["orcid"],
                contrib_id_type="orcid",
                authenticated=verified,
            )
        if person.get("family_name"):
            name = _sub(contrib, "name")
            _sub(name, "surname", person["family_name"])
            if person.get("given_name"):
                _sub(name, "given-names", person["given_name"])
        else:
            _sub(contrib, "string-name", person["display_name"])
        for aff in person.get("affiliations", []):
            key = (aff["name"], aff.get("ror"))
            rid = affiliations.setdefault(key, f"aff{len(affiliations) + 1}")
            _sub(contrib, "xref", ref_type="aff", rid=rid)
    for (name, ror), rid in affiliations.items():
        wrap = _sub(_sub(group, "aff", id=rid), "institution-wrap")
        _sub(wrap, "institution", name)
        if ror:
            _sub(wrap, "institution-id", ror, institution_id_type="ror")


def build(article: dict[str, Any], primary_language: str | None) -> ET.Element:
    """The <article> element (front matter only) for one published article."""
    texts = article["texts"]
    primary = next((t for t in texts if t["language"] == primary_language), None)
    primary = primary or (texts[0] if texts else None)
    others = [t for t in texts if t is not primary]

    root = ET.Element(
        "article",
        {"xmlns:xlink": _XLINK, "xmlns:ali": _ALI, "dtd-version": DTD_VERSION},
    )
    if primary:
        root.set(_LANG, primary["language"])
    front = _sub(root, "front")
    _journal_meta(front, article["journal"])

    meta = _sub(front, "article-meta")
    _sub(meta, "article-id", str(article["id"]), pub_id_type="publisher-id")
    if article.get("doi"):
        _sub(meta, "article-id", article["doi"], pub_id_type="doi")
    if article.get("article_type"):
        group = _sub(
            _sub(meta, "article-categories"), "subj-group", subj_group_type="heading"
        )
        _sub(group, "subject", article["article_type"])

    titles = _sub(meta, "title-group")
    _sub(titles, "article-title", primary["title"] if primary else None)
    for t in others:
        if t["title"]:
            group = _sub(titles, "trans-title-group", xml__lang=t["language"])
            _sub(group, "trans-title", t["title"])

    _contributors(meta, article["contributors"])

    published = article.get("published_at")
    if published:
        date = _sub(meta, "pub-date", publication_format="electronic", date_type="pub")
        _sub(date, "day", f"{published.day:02d}")
        _sub(date, "month", f"{published.month:02d}")
        _sub(date, "year", str(published.year))
    issue = article["issue"]
    if issue.get("volume"):
        _sub(meta, "volume", str(issue["volume"]))
    if issue.get("number"):
        _sub(meta, "issue", issue["number"])
    if article.get("article_number"):
        _sub(meta, "elocation-id", article["article_number"])
    elif article.get("first_page"):
        _sub(meta, "fpage", article["first_page"])
        if article.get("last_page"):
            _sub(meta, "lpage", article["last_page"])

    if article.get("license_url"):
        license_ = _sub(
            _sub(meta, "permissions"), "license", xlink__href=article["license_url"]
        )
        _sub(license_, "ali:license_ref", article["license_url"])
    _sub(meta, "self-uri", xlink__href=article["url"])

    if primary and primary["abstract"]:
        _sub(_sub(meta, "abstract"), "p", primary["abstract"])
    for t in others:
        if t["abstract"]:
            _sub(
                _sub(meta, "trans-abstract", xml__lang=t["language"]),
                "p",
                t["abstract"],
            )
    for t in texts:
        if t["keywords"]:
            group = _sub(meta, "kwd-group", xml__lang=t["language"])
            for keyword in t["keywords"]:
                _sub(group, "kwd", keyword)
    return root


def has_issn(journal: Any) -> Any:
    """SQL condition on the Journal model: JATS Publishing requires an <issn>."""
    return or_(journal.issn_print.isnot(None), journal.issn_online.isnot(None))


async def document(
    db: AsyncSession, short_name: str, article_id: uuid.UUID
) -> ET.Element:
    """The JATS element for a published article; raises like `public.article`
    (404, or ArticleWithdrawnError for a withdrawn one)."""
    data = await public.article(db, short_name, article_id)
    journal = await public.journal_by_short_name(db, short_name)
    if not (journal.issn_print or journal.issn_online):
        raise problem(
            404, "not-found", "Not Found", "JATS export needs the journal's ISSN"
        )
    return build(data, journal.primary_language)


def serialize(root: ET.Element) -> bytes:
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True)
