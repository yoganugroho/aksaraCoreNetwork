"""
Article → DOAJ article JSON, API v4 (task X12; DOAJ's IncomingAPIArticle,
checked 2026-11-18 at https://doaj.org/docs/api/). Pure: takes the public
article from `publishing.public.article` plus `primary_language`, like the
Crossref builder.

DOAJ needs a title and at least one ISSN; ORCID iDs as full https URLs;
print and online ISSN must differ; a link's type is "fulltext" with a
content type of PDF, HTML, ePUB or XML. Journal title, publisher, country
and language are filled in by DOAJ from the journal's record.
"""

from __future__ import annotations

from typing import Any

_ORCID_PREFIX = "https://orcid.org/"


def _primary(article: dict[str, Any]) -> dict[str, Any] | None:
    texts = [t for t in article["texts"] if t.get("title")]
    primary = article.get("primary_language")
    return next((t for t in texts if t["language"] == primary), None) or (
        texts[0] if texts else None
    )


def preflight(article: dict[str, Any], api_key_set: bool) -> list[str]:
    problems = []
    journal = article["journal"]
    if article.get("status") != "PUBLISHED":
        problems.append("Only a published article can be sent to DOAJ.")
    if not api_key_set:
        problems.append("No DOAJ API key is set. Add it in the indexing settings.")
    issns = [journal.get("issn_print"), journal.get("issn_online")]
    if not any(issns):
        problems.append(
            "The journal has no ISSN. DOAJ needs the ISSN it has on record for "
            "the journal."
        )
    elif issns[0] and issns[0] == issns[1]:
        problems.append("The print and online ISSN are the same; DOAJ refuses that.")
    if not _primary(article):
        problems.append("The article has no title.")
    return problems


def build(article: dict[str, Any]) -> dict[str, Any]:
    journal, issue = article["journal"], article["issue"]
    primary = _primary(article) or {}
    identifiers = []
    if article.get("doi"):
        identifiers.append({"type": "doi", "id": article["doi"]})
    if journal.get("issn_print"):
        identifiers.append({"type": "pissn", "id": journal["issn_print"]})
    if journal.get("issn_online"):
        identifiers.append({"type": "eissn", "id": journal["issn_online"]})

    authors = []
    for person in article["contributors"]:
        author: dict[str, str] = {"name": person["display_name"]}
        affiliations = "; ".join(a["name"] for a in person.get("affiliations", []))
        if affiliations:
            author["affiliation"] = affiliations
        if (person.get("orcid") or "").startswith(_ORCID_PREFIX):
            author["orcid_id"] = person["orcid"]
        authors.append(author)

    journal_part: dict[str, str] = {}
    if issue.get("volume"):
        journal_part["volume"] = str(issue["volume"])
    if issue.get("number"):
        journal_part["number"] = issue["number"]
    if article.get("first_page"):
        journal_part["start_page"] = article["first_page"]
    elif article.get("article_number"):
        journal_part["start_page"] = article["article_number"]
    if article.get("last_page"):
        journal_part["end_page"] = article["last_page"]

    bibjson: dict[str, Any] = {
        "title": primary.get("title"),
        "identifier": identifiers,
        "author": authors,
        "journal": journal_part,
        # The landing page always exists; a PDF galley may not
        "link": [{"type": "fulltext", "url": article["url"], "content_type": "HTML"}],
    }
    if primary.get("abstract"):
        bibjson["abstract"] = primary["abstract"]
    if primary.get("keywords"):
        bibjson["keywords"] = list(primary["keywords"])
    published = article.get("published_at")
    if published:
        bibjson["year"] = str(published.year)
        bibjson["month"] = str(published.month)
    return {"bibjson": bibjson}
