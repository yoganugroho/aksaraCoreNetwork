"""
Crossref deposit XML for one published journal article (task X10).

Schema 5.4.0, not the newest 5.5.0: 5.5.0 uses XSD 1.1 assertions, which
lxml can't check, and nothing we send needs 5.5.0. Crossref accepts both.

`preflight` lists problems in words a manager can act on, before anything is
built or sent. `build` is pure: the public article (from
`publishing.public.article`, so only public metadata goes out, plus the
journal's `primary_language` under that key), the journal's
indexing settings and the batch id and timestamp give the XML. It never sees
the Crossref password; the sender (X11) adds credentials.

`assign_doi` gives an article without a DOI `{prefix}/{short_name}.{n}` from
the journal's counter (m2-domain-model decision 6), written through
publishing's `apply_doi`.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.journal import Journal
from app.models.journal_indexing_settings import JournalIndexingSettings
from app.models.publishing import Article
from app.publishing.service import apply_doi

SCHEMA_VERSION = "5.4.0"
CROSSREF_NS = f"http://www.crossref.org/schema/{SCHEMA_VERSION}"
_SCHEMA_URL = f"https://www.crossref.org/schemas/crossref{SCHEMA_VERSION}.xsd"
_JATS_NS = "http://www.ncbi.nlm.nih.gov/JATS1"
_AI_NS = "http://www.crossref.org/AccessIndicators.xsd"
_XSI = "http://www.w3.org/2001/XMLSchema-instance"
_ORCID = re.compile(r"^https://orcid\.org/(\d{4}-\d{4}-\d{4}-\d{3}[\dX])$")
_YEAR = re.compile(r"\b(\d{4})\b")


def orcid_checksum_ok(orcid_id: str) -> bool:
    """ISO 7064 11-2 check digit, as ORCID specifies."""
    digits = orcid_id.replace("-", "")
    total = 0
    for ch in digits[:-1]:
        total = (total + int(ch)) * 2
    check = (12 - total % 11) % 11
    return digits[-1] == ("X" if check == 10 else str(check))


def preflight(
    article: dict[str, Any],
    settings: JournalIndexingSettings | None,
    password_set: bool,
) -> list[str]:
    """Everything that would stop a deposit, as messages for the manager."""
    problems = []
    journal = article["journal"]
    if article.get("status") != "PUBLISHED" or not article.get("published_at"):
        problems.append("Only a published article can be registered.")
    if not (journal.get("issn_print") or journal.get("issn_online")):
        problems.append(
            "The journal has no ISSN. Add the print or online ISSN in the "
            "journal settings."
        )
    prefix = settings.doi_prefix if settings else None
    if not prefix:
        problems.append("No DOI prefix is set. Add it in the indexing settings.")
    elif article.get("doi") and not article["doi"].lower().startswith(
        f"{prefix.lower()}/"
    ):
        problems.append(
            f"The DOI {article['doi']} doesn't use the journal's prefix {prefix}, "
            "so this Crossref account can't register it."
        )
    if not (settings and settings.crossref_depositor_name):
        problems.append("No Crossref depositor name is set in the indexing settings.")
    if not (settings and settings.crossref_depositor_email):
        problems.append("No Crossref depositor email is set in the indexing settings.")
    if not (settings and settings.crossref_username and password_set):
        problems.append(
            "The Crossref username or password is missing from the indexing settings."
        )
    if not _primary_title(article):
        problems.append("The article has no title.")
    for person in article["contributors"]:
        match = _ORCID.match(person.get("orcid") or "")
        if person.get("orcid") and not (match and orcid_checksum_ok(match[1])):
            problems.append(
                f"The ORCID iD of {person['display_name']} ({person['orcid']}) "
                "isn't valid. Check it on the article."
            )
    url = urlparse(article.get("url") or "")
    if url.scheme != "https" or url.hostname in (None, "localhost", "127.0.0.1"):
        problems.append(
            f"The article page {article.get('url')!r} isn't a public https address, "
            "so the DOI would point nowhere. Set PUBLIC_WEB_URL to the site's "
            "address."
        )
    return problems


def _primary_title(article: dict[str, Any]) -> dict[str, Any] | None:
    texts = [t for t in article["texts"] if t.get("title")]
    primary = article.get("primary_language")
    return next((t for t in texts if t["language"] == primary), None) or (
        texts[0] if texts else None
    )


def _sub(
    parent: ET.Element, tag: str, text: str | None = None, **attrs: str
) -> ET.Element:
    el = ET.SubElement(parent, tag, attrs)
    el.text = text
    return el


def _date(parent: ET.Element, when: datetime) -> None:
    date = _sub(parent, "publication_date", media_type="online")
    _sub(date, "month", f"{when.month:02d}")
    _sub(date, "day", f"{when.day:02d}")
    _sub(date, "year", str(when.year))


def _contributors(parent: ET.Element, people: list[dict[str, Any]]) -> None:
    if not people:
        return
    group = _sub(parent, "contributors")
    for n, person in enumerate(people):
        name = _sub(
            group,
            "person_name",
            sequence="first" if n == 0 else "additional",
            contributor_role="author",
        )
        # Crossref needs a surname; a single name goes there
        if person.get("given_name") and person.get("family_name"):
            _sub(name, "given_name", person["given_name"])
        _sub(name, "surname", person.get("family_name") or person["display_name"])
        if person.get("affiliations"):
            affiliations = _sub(name, "affiliations")
            for aff in person["affiliations"]:
                institution = _sub(affiliations, "institution")
                _sub(institution, "institution_name", aff["name"])
                if aff.get("ror"):
                    _sub(institution, "institution_id", aff["ror"], type="ror")
        if person.get("orcid"):
            verified = "true" if person.get("orcid_verified") else "false"
            _sub(name, "ORCID", person["orcid"], authenticated=verified)


def _citation(parent: ET.Element, n: int, ref: dict[str, Any]) -> None:
    """The raw string always; structured fields only where an editor
    accepted them (publishing PB9)."""
    citation = _sub(parent, "citation", key=f"ref{n}")
    fields = ref.get("structured") or {}
    if fields.get("container"):
        _sub(citation, "journal_title", fields["container"])
    if fields.get("authors"):
        _sub(citation, "author", fields["authors"][0])
    for key in ("volume", "issue"):
        if fields.get(key):
            _sub(citation, key, fields[key])
    if fields.get("pages"):
        _sub(citation, "first_page", re.split(r"\s*[-–]\s*", fields["pages"])[0])
    year = _YEAR.search(fields.get("year") or "")
    if year:
        _sub(citation, "cYear", year[1])
    if ref.get("doi"):
        _sub(citation, "doi", ref["doi"])
    if fields.get("title"):
        _sub(citation, "article_title", fields["title"])
    _sub(citation, "unstructured_citation", ref["raw"])


def build(
    article: dict[str, Any],
    settings: JournalIndexingSettings,
    *,
    batch_id: str,
    timestamp: int,
) -> bytes:
    """The deposit document. Call `preflight` first; this assumes it passed."""
    journal, issue = article["journal"], article["issue"]
    root = ET.Element(
        "doi_batch",
        {
            "xmlns": CROSSREF_NS,
            "xmlns:xsi": _XSI,
            "xmlns:jats": _JATS_NS,
            "xmlns:ai": _AI_NS,
            "version": SCHEMA_VERSION,
            "xsi:schemaLocation": f"{CROSSREF_NS} {_SCHEMA_URL}",
        },
    )
    head = _sub(root, "head")
    _sub(head, "doi_batch_id", batch_id)
    _sub(head, "timestamp", str(timestamp))
    depositor = _sub(head, "depositor")
    _sub(depositor, "depositor_name", settings.crossref_depositor_name)
    _sub(depositor, "email_address", settings.crossref_depositor_email)
    _sub(head, "registrant", journal.get("publisher") or journal["name"])

    body = _sub(_sub(root, "body"), "journal")
    meta = _sub(body, "journal_metadata")
    _sub(meta, "full_title", journal["name"])
    if journal.get("issn_print"):
        _sub(meta, "issn", journal["issn_print"], media_type="print")
    if journal.get("issn_online"):
        _sub(meta, "issn", journal["issn_online"], media_type="electronic")

    journal_issue = _sub(body, "journal_issue")
    _date(journal_issue, issue.get("published_at") or article["published_at"])
    if issue.get("volume"):
        _sub(_sub(journal_issue, "journal_volume"), "volume", str(issue["volume"]))
    if issue.get("number"):
        _sub(journal_issue, "issue", issue["number"])

    primary = _primary_title(article)
    item = _sub(body, "journal_article", publication_type="full_text")
    if primary:
        item.set("language", primary["language"].split("-")[0])
    _sub(_sub(item, "titles"), "title", primary["title"] if primary else None)
    _contributors(item, article["contributors"])
    # Abstracts in every public language; only the primary title (Crossref's
    # second title slot means "original language of a translation")
    for text in article["texts"]:
        if text.get("abstract"):
            abstract = _sub(item, "jats:abstract", **{"xml:lang": text["language"]})
            _sub(abstract, "jats:p", text["abstract"])
    _date(item, article["published_at"])
    if article.get("first_page"):
        pages = _sub(item, "pages")
        _sub(pages, "first_page", article["first_page"])
        if article.get("last_page"):
            _sub(pages, "last_page", article["last_page"])
    elif article.get("article_number"):
        _sub(
            _sub(item, "publisher_item"),
            "item_number",
            article["article_number"],
            item_number_type="article_number",
        )
    if article.get("license_url"):
        program = _sub(item, "ai:program", name="AccessIndicators")
        _sub(program, "ai:license_ref", article["license_url"], applies_to="vor")
    doi_data = _sub(item, "doi_data")
    _sub(doi_data, "doi", article["doi"])
    _sub(doi_data, "resource", article["url"])
    if article.get("references"):
        citations = _sub(item, "citation_list")
        for n, ref in enumerate(article["references"], start=1):
            _citation(citations, n, ref)
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True)


async def assign_doi(db: AsyncSession, article: Article) -> str:
    """The article's DOI, generating `{prefix}/{pattern}` from the journal's
    counter when it has none (decision 6). No commit."""
    if article.doi:
        return article.doi
    settings = await db.scalar(
        select(JournalIndexingSettings)
        .where(JournalIndexingSettings.journal_id == article.journal_id)
        .with_for_update()
    )
    journal = await db.get(Journal, article.journal_id)
    while True:  # skip numbers someone already typed by hand
        settings.doi_counter += 1
        suffix = settings.doi_suffix_pattern.format(
            short_name=journal.short_name, n=settings.doi_counter
        )
        try:
            await apply_doi(db, article, f"{settings.doi_prefix}/{suffix}")
            return article.doi
        except HTTPException as e:
            if e.status_code != 409:
                raise
