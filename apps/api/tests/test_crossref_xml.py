"""
Crossref deposit XML and pre-flight check (task X10). The builder is pure,
so most tests need no database; the output is validated against the
vendored Crossref 5.4.0 schema. DOI assignment runs against the real
database.
"""

import copy
from datetime import UTC, datetime
from pathlib import Path

import pytest
from lxml import etree

from app.indexing.crossref.deposit_xml import (
    assign_doi,
    build,
    orcid_checksum_ok,
    preflight,
)
from app.models.journal import Journal
from app.models.journal_indexing_settings import JournalIndexingSettings
from app.models.publishing import Article, Issue

XSD = Path(__file__).parent / "schemas" / "crossref-5.4.0" / "crossref5.4.0.xsd"
SCHEMA = etree.XMLSchema(etree.parse(str(XSD), etree.XMLParser(no_network=True)))
NS = {
    "c": "http://www.crossref.org/schema/5.4.0",
    "jats": "http://www.ncbi.nlm.nih.gov/JATS1",
    "ai": "http://www.crossref.org/AccessIndicators.xsd",
}
WHEN = datetime(2024, 5, 1, 9, 0, tzinfo=UTC)

ARTICLE = {
    "id": "6f1c2a52-6f66-4a4e-9a0a-2b4c9c8f2e10",
    "status": "PUBLISHED",
    "primary_language": "en",
    "journal": {
        "short_name": "eco",
        "name": "Journal of Ecology & Soil",
        "issn_print": None,
        "issn_online": "2049-3630",
        "publisher": "Eco <Press>",
    },
    "issue": {"volume": 3, "number": "2", "year": 2024, "published_at": WHEN},
    "texts": [
        {
            "language": "id",
            "title": "Karbon tanah",
            "abstract": "Tanaman penutup.",
            "keywords": [],
        },
        {
            "language": "en",
            "title": "Soil <carbon> & roots",
            "abstract": "Cover crops add carbon & nitrogen.",
            "keywords": ["soil"],
        },
    ],
    "contributors": [
        {
            "display_name": "Ana Núñez",
            "given_name": "Ana",
            "family_name": "Núñez",
            "orcid": "https://orcid.org/0000-0002-1825-0097",
            "orcid_verified": True,
            "affiliations": [
                {"name": "Soil Lab", "ror": "https://ror.org/05dxps055"},
                {"name": "Field Station", "ror": None},
            ],
        },
        {
            "display_name": "田中 博",
            "given_name": None,
            "family_name": None,
            "orcid": None,
            "orcid_verified": False,
            "affiliations": [],
        },
    ],
    "references": [
        {
            "raw": "Smith J (2020) Cover crops. Soil Sci 12:1-9.",
            "doi": "10.1000/xyz123",
            "structured": {
                "authors": ["Smith J"],
                "title": "Cover crops",
                "container": "Soil Sci",
                "year": "2020",
                "volume": "12",
                "pages": "1-9",
            },
        },
        {"raw": "An unparsed reference with < and &.", "doi": None, "structured": None},
    ],
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "doi": "10.5555/eco.1",
    "first_page": "10",
    "last_page": "19",
    "article_number": None,
    "published_at": WHEN,
    "url": "https://journals.example.org/j/eco/articles/6f1c2a52-6f66-4a4e-9a0a-2b4c9c8f2e10",
}


def _settings(**kw):
    values = {
        "doi_prefix": "10.5555",
        "doi_suffix_pattern": "{short_name}.{n}",
        "doi_counter": 0,
        "crossref_depositor_name": "Eco Press",
        "crossref_depositor_email": "doi@eco.example.org",
        "crossref_username": "ecop",
    }
    return JournalIndexingSettings(**{**values, **kw})


def _article(**changes):
    a = copy.deepcopy(ARTICLE)
    a.update(changes)
    return a


def _xml(article=None, settings=None):
    out = build(
        article or ARTICLE,
        settings or _settings(),
        batch_id="eco-1",
        timestamp=20240501090000000,
    )
    assert out.startswith(b"<?xml")
    doc = etree.fromstring(out)
    SCHEMA.assertValid(doc)
    return doc


def _x(doc, path):
    return doc.xpath(path, namespaces=NS)


# ── The XML ───────────────────────────────────────────────────────────────


def test_a_complete_article_validates():
    doc = _xml()
    assert doc.get("version") == "5.4.0"
    assert _x(doc, "//c:head/c:depositor/c:email_address/text()") == [
        "doi@eco.example.org"
    ]
    assert _x(doc, "//c:registrant/text()") == ["Eco <Press>"]
    assert _x(doc, "//c:journal_metadata/c:issn/text()") == ["2049-3630"]
    assert _x(doc, "//c:journal_metadata/c:issn/@media_type") == ["electronic"]
    assert _x(doc, "//c:journal_volume/c:volume/text()") == ["3"]
    art = "//c:journal_article/"
    assert _x(doc, art + "@language") == ["en"]
    assert _x(doc, art + "c:titles/c:title/text()") == ["Soil <carbon> & roots"]
    assert _x(doc, art + "jats:abstract/@xml:lang") == ["id", "en"]
    assert _x(doc, art + "c:pages/c:first_page/text()") == ["10"]
    assert _x(doc, art + "ai:program/ai:license_ref/text()") == [
        "https://creativecommons.org/licenses/by/4.0/"
    ]
    assert _x(doc, art + "c:doi_data/c:doi/text()") == ["10.5555/eco.1"]
    assert _x(doc, art + "c:doi_data/c:resource/text()") == [ARTICLE["url"]]


def test_contributors_with_orcid_affiliations_and_non_latin_names():
    doc = _xml()
    first, second = _x(doc, "//c:contributors/c:person_name")
    assert first.get("sequence") == "first" and second.get("sequence") == "additional"
    assert first.findtext("c:surname", namespaces=NS) == "Núñez"
    assert (
        first.findtext("c:ORCID", namespaces=NS) == ARTICLE["contributors"][0]["orcid"]
    )
    assert first.find("c:ORCID", NS).get("authenticated") == "true"
    names = first.xpath(
        "c:affiliations/c:institution/c:institution_name/text()", namespaces=NS
    )
    assert names == ["Soil Lab", "Field Station"]
    assert first.xpath("c:affiliations//c:institution_id/@type", namespaces=NS) == [
        "ror"
    ]
    # A single name goes in surname
    assert second.findtext("c:surname", namespaces=NS) == "田中 博"
    assert second.find("c:given_name", NS) is None


def test_references_go_into_the_citation_list():
    doc = _xml()
    first, second = _x(doc, "//c:citation_list/c:citation")
    assert first.get("key") == "ref1"
    assert first.findtext("c:doi", namespaces=NS) == "10.1000/xyz123"
    assert first.findtext("c:journal_title", namespaces=NS) == "Soil Sci"
    assert first.findtext("c:first_page", namespaces=NS) == "1"
    assert first.findtext("c:cYear", namespaces=NS) == "2020"
    assert second.findtext("c:unstructured_citation", namespaces=NS) == (
        "An unparsed reference with < and &."
    )
    assert second.find("c:doi", NS) is None


def test_special_characters_are_escaped():
    raw = build(ARTICLE, _settings(), batch_id="eco-1", timestamp=1)
    assert b"Soil &lt;carbon&gt; &amp; roots" in raw
    assert "Núñez".encode() in raw and "田中 博".encode() in raw


def test_a_minimal_article_with_an_article_number():
    sparse = _article(
        references=[],
        license_url=None,
        first_page=None,
        last_page=None,
        article_number="e1042",
        contributors=[],
        texts=[{"language": "en", "title": "Short", "abstract": None, "keywords": []}],
        issue={"volume": None, "number": None, "year": 2024, "published_at": None},
        journal={**ARTICLE["journal"], "issn_print": "1234-5679", "publisher": None},
    )
    doc = _xml(sparse)
    assert _x(doc, "//c:publisher_item/c:item_number/text()") == ["e1042"]
    assert _x(doc, "//c:registrant/text()") == ["Journal of Ecology & Soil"]
    assert not _x(doc, "//c:citation_list")


# ── Pre-flight ────────────────────────────────────────────────────────────


def test_a_complete_article_passes():
    assert preflight(ARTICLE, _settings(), password_set=True) == []


@pytest.mark.parametrize(
    ("change", "settings", "password_set", "expected"),
    [
        ({"journal": {**ARTICLE["journal"], "issn_online": None}}, {}, True, "no ISSN"),
        ({}, {"doi_prefix": None}, True, "No DOI prefix"),
        ({"doi": "10.9999/elsewhere.1"}, {}, True, "doesn't use the journal's prefix"),
        (
            {
                "contributors": [
                    {
                        **ARTICLE["contributors"][0],
                        "orcid": "https://orcid.org/0000-0002-1825-0098",
                    }
                ]
            },
            {},
            True,
            "ORCID iD of Ana Núñez",
        ),
        (
            {"url": "http://localhost:3001/j/eco/articles/x"},
            {},
            True,
            "public https address",
        ),
        ({}, {"crossref_depositor_email": None}, True, "depositor email"),
        ({}, {}, False, "username or password"),
        ({"status": "WITHDRAWN"}, {}, True, "Only a published article"),
        ({"texts": []}, {}, True, "no title"),
    ],
)
def test_each_problem_has_its_own_message(change, settings, password_set, expected):
    problems = preflight(_article(**change), _settings(**settings), password_set)
    assert len(problems) == 1, problems
    assert expected in problems[0]
    assert "Traceback" not in problems[0] and "xsd" not in problems[0].lower()


def test_without_any_settings():
    problems = preflight(ARTICLE, None, password_set=False)
    assert any("No DOI prefix" in p for p in problems)
    assert any("username or password" in p for p in problems)


def test_orcid_checksum():
    assert orcid_checksum_ok("0000-0002-1825-0097")
    assert orcid_checksum_ok("0000-0002-9079-593X")
    assert not orcid_checksum_ok("0000-0002-1825-0098")


# ── DOI assignment ────────────────────────────────────────────────────────


@pytest.fixture
async def journal_world(db_session):
    journal = Journal(name="Eco", short_name="eco")
    db_session.add(journal)
    await db_session.flush()
    issue = Issue(journal_id=journal.id, year=2024)
    db_session.add_all(
        [issue, JournalIndexingSettings(journal_id=journal.id, doi_prefix="10.5555")]
    )
    await db_session.flush()

    def article(doi=None):
        a = Article(
            journal_id=journal.id,
            issue_id=issue.id,
            source="MANUAL",
            status="PUBLISHED",
            published_at=WHEN,
            doi=doi,
        )
        db_session.add(a)
        return a

    return journal, article


async def test_assign_doi_uses_the_counter_and_skips_taken_numbers(
    db_session, journal_world
):
    journal, article = journal_world
    article(doi="10.5555/eco.2")  # typed by hand earlier
    first, second, kept = article(), article(), article(doi="10.5555/own")
    await db_session.flush()
    assert await assign_doi(db_session, first) == "10.5555/eco.1"
    assert await assign_doi(db_session, second) == "10.5555/eco.3"
    assert await assign_doi(db_session, kept) == "10.5555/own"
    await db_session.commit()
    settings = await db_session.get(JournalIndexingSettings, journal.id)
    assert settings.doi_counter == 3
