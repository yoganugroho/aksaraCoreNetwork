"""
Article → `oai_dc` (unqualified Dublin Core) for OAI-PMH (task X7). Pure:
takes the public article built by `publishing.public.article`, so only what
the public page shows goes out (unapproved machine translations never do).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

OAI_DC_NS = "http://www.openarchives.org/OAI/2.0/oai_dc/"
DC_NS = "http://purl.org/dc/elements/1.1/"
_XML_LANG = "xml:lang"


def _issue_label(issue: dict[str, Any]) -> str:
    parts = []
    if issue.get("volume"):
        parts.append(f"Vol. {issue['volume']}")
    if issue.get("number"):
        parts.append(f"No. {issue['number']}")
    parts.append(f"({issue['year']})")
    return " ".join(parts)


def _pages(article: dict[str, Any]) -> str | None:
    if article.get("article_number"):
        return article["article_number"]
    first, last = article.get("first_page"), article.get("last_page")
    if first and last:
        return f"{first}-{last}"
    return first


def _creator(person: dict[str, Any]) -> str:
    family, given = person.get("family_name"), person.get("given_name")
    if family and given:
        return f"{family}, {given}"
    return family or person["display_name"]


def build(article: dict[str, Any]) -> ET.Element:
    """The <oai_dc:dc> element for one published article."""
    dc = ET.Element(
        "oai_dc:dc",
        {
            "xmlns:oai_dc": OAI_DC_NS,
            "xmlns:dc": DC_NS,
            "xsi:schemaLocation": (
                f"{OAI_DC_NS} http://www.openarchives.org/OAI/2.0/oai_dc.xsd"
            ),
        },
    )

    def add(name: str, value: str | None, lang: str | None = None) -> None:
        if value:
            el = ET.SubElement(dc, f"dc:{name}", {_XML_LANG: lang} if lang else {})
            el.text = value

    texts = article["texts"]
    journal, issue = article["journal"], article["issue"]
    for t in texts:
        add("title", t["title"], t["language"])
    for person in article["contributors"]:
        add("creator", _creator(person))
    for t in texts:
        for keyword in t["keywords"]:
            add("subject", keyword, t["language"])
    for t in texts:
        add("description", t["abstract"], t["language"])
    add("publisher", journal.get("publisher"))
    if article.get("published_at"):
        add("date", article["published_at"].date().isoformat())
    add("type", "info:eu-repo/semantics/article")
    add("type", "info:eu-repo/semantics/publishedVersion")
    add("type", article.get("article_type"))
    add("identifier", article["url"])
    if article.get("doi"):
        add("identifier", f"https://doi.org/{article['doi']}")
    source = "; ".join(
        p for p in (journal["name"], _issue_label(issue), _pages(article)) if p
    )
    add("source", source)
    for issn in (journal.get("issn_print"), journal.get("issn_online")):
        add("source", issn)
    for language in sorted({t["language"] for t in texts}):
        add("language", language)
    add("rights", article.get("license_url"))
    return dc
