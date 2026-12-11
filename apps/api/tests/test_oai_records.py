"""
OAI-PMH record verbs with `oai_dc` (task X7): GetRecord, ListIdentifiers,
ListRecords, selective harvesting, sets, resumption tokens and deleted
records. Real database (create_all); articles are inserted directly with
fixed datestamps. Every response is checked against the vendored XSDs.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import settings
from app.indexing.oai import protocol
from app.indexing.oai.protocol import oai_identifier
from app.models.journal import Journal
from app.models.publishing import (
    Article,
    ArticleContributor,
    ArticleText,
    Issue,
)

from .test_oai_protocol import HOST, NS, _error, _oai, _text, client, oai_on

__all__ = ["client", "oai_on"]  # fixtures used by name

DC = {**NS, "dc": "http://purl.org/dc/elements/1.1/"}
DAY = datetime(2024, 5, 1, tzinfo=UTC)


def _at(hours: int) -> datetime:
    return DAY + timedelta(hours=hours)


def _article(journal, issue, stamp, status="PUBLISHED", **kw):
    return Article(
        journal_id=journal.id,
        issue_id=issue.id,
        source="MANUAL",
        status=status,
        published_at=None if status == "SCHEDULED" else DAY,
        withdrawn_at=DAY if status == "WITHDRAWN" else None,
        withdrawn_reason="Duplicate" if status == "WITHDRAWN" else None,
        updated_at=stamp,
        **kw,
    )


@pytest.fixture
async def world(db_session):
    """eco: four published (one fully described), one withdrawn, one
    scheduled; geo: one published. Datestamps an hour apart from DAY."""
    eco = Journal(
        name="Journal of Ecology & Soil",
        short_name="eco",
        publisher="Eco Press",
        issn_online="2049-3630",
        primary_language="en",
    )
    geo = Journal(name="Geo Letters", short_name="geo")
    db_session.add_all([eco, geo])
    await db_session.flush()
    eco_issue = Issue(
        journal_id=eco.id,
        volume=3,
        number="2",
        year=2024,
        status="PUBLISHED",
        published_at=DAY,
    )
    geo_issue = Issue(
        journal_id=geo.id, year=2024, status="PUBLISHED", published_at=DAY
    )
    db_session.add_all([eco_issue, geo_issue])
    await db_session.flush()

    full = _article(
        eco,
        eco_issue,
        _at(0),
        doi="10.5555/eco.1",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        first_page="10",
        last_page="19",
        article_type="Research article",
    )
    others = [_article(eco, eco_issue, _at(h)) for h in (1, 2, 3)]
    withdrawn = _article(eco, eco_issue, _at(4), status="WITHDRAWN")
    scheduled = _article(eco, eco_issue, _at(5), status="SCHEDULED")
    geo_article = _article(geo, geo_issue, _at(6))
    db_session.add_all([full, *others, withdrawn, scheduled, geo_article])
    await db_session.flush()
    db_session.add_all(
        [
            ArticleText(
                article_id=full.id,
                language="en",
                title="Soil <carbon> & roots",
                abstract="Cover crops add carbon.",
                keywords=["soil", "carbon"],
            ),
            ArticleText(
                article_id=full.id,
                language="id",
                title="Karbon tanah",
                abstract="Tanaman penutup.",
                keywords=["tanah"],
            ),
            # Machine-translated and not approved: never public (decision 9)
            ArticleText(
                article_id=full.id,
                language="fr",
                title="Carbone du sol",
                machine_translated=True,
            ),
            ArticleContributor(
                article_id=full.id,
                position=1,
                display_name="Ana Núñez",
                given_name="Ana",
                family_name="Núñez",
                orcid_id="0000-0002-1825-0097",
            ),
            ArticleContributor(
                article_id=full.id, position=2, display_name="Tanaka Hiro"
            ),
        ]
    )
    await db_session.commit()
    return {
        "full": full,
        "others": others,
        "withdrawn": withdrawn,
        "scheduled": scheduled,
        "geo": geo_article,
    }


def _ids(doc):
    return doc.xpath("//o:header/o:identifier/text()", namespaces=NS)


def _id(article):
    return oai_identifier(article.id)


# ── GetRecord ─────────────────────────────────────────────────────────────


async def test_get_record_in_oai_dc(client, world):
    full = world["full"]
    doc = await _oai(
        client, f"verb=GetRecord&identifier={_id(full)}&metadataPrefix=oai_dc"
    )
    header = "o:GetRecord/o:record/o:header/o:"
    assert _text(doc, header + "identifier") == f"oai:{HOST}:article/{full.id}"
    assert _text(doc, header + "datestamp") == "2024-05-01T00:00:00Z"
    assert _text(doc, header + "setSpec") == "journal:eco"

    def dc(name):
        return doc.xpath(f"//dc:{name}/text()", namespaces=DC)

    assert dc("title") == ["Soil <carbon> & roots", "Karbon tanah"]  # no "fr"
    assert doc.xpath("//dc:title/@xml:lang", namespaces=DC) == ["en", "id"]
    assert dc("creator") == ["Núñez, Ana", "Tanaka Hiro"]
    assert dc("subject") == ["soil", "carbon", "tanah"]
    assert dc("description") == ["Cover crops add carbon.", "Tanaman penutup."]
    assert dc("publisher") == ["Eco Press"]
    assert dc("date") == ["2024-05-01"]
    assert "Research article" in dc("type")
    assert dc("identifier") == [
        f"{settings.public_web_url}/j/eco/articles/{full.id}",
        "https://doi.org/10.5555/eco.1",
    ]
    assert dc("source") == [
        "Journal of Ecology & Soil; Vol. 3 No. 2 (2024); 10-19",
        "2049-3630",
    ]
    assert dc("language") == ["en", "id"]
    assert dc("rights") == ["https://creativecommons.org/licenses/by/4.0/"]


async def test_a_withdrawn_article_is_a_deleted_record(client, world):
    ident = _id(world["withdrawn"])
    doc = await _oai(client, f"verb=GetRecord&identifier={ident}&metadataPrefix=oai_dc")
    assert doc.find("o:GetRecord/o:record/o:header", NS).get("status") == "deleted"
    assert doc.find("o:GetRecord/o:record/o:metadata", NS) is None


async def test_get_record_for_what_isnt_public(client, world):
    for ident in (_id(world["scheduled"]), f"oai:{HOST}:article/nope", "x"):
        doc = await _oai(
            client, f"verb=GetRecord&identifier={ident}&metadataPrefix=oai_dc"
        )
        assert _error(doc) == "idDoesNotExist"


# ── Lists, sets and dates ─────────────────────────────────────────────────


async def test_list_identifiers_in_datestamp_order(client, world):
    doc = await _oai(client, "verb=ListIdentifiers&metadataPrefix=oai_dc")
    expected = [world["full"], *world["others"], world["withdrawn"], world["geo"]]
    assert _ids(doc) == [_id(a) for a in expected]
    assert doc.find("o:ListIdentifiers/o:resumptionToken", NS) is None
    deleted = doc.xpath(
        "//o:header[@status='deleted']/o:identifier/text()", namespaces=NS
    )
    assert deleted == [_id(world["withdrawn"])]


async def test_list_records_has_metadata_except_for_deleted(client, world):
    doc = await _oai(client, "verb=ListRecords&metadataPrefix=oai_dc&set=journal:eco")
    records = doc.findall("o:ListRecords/o:record", NS)
    assert len(records) == 5
    with_metadata = [r.find("o:metadata", NS) is not None for r in records]
    assert with_metadata == [True, True, True, True, False]


async def test_sets(client, world):
    doc = await _oai(
        client, "verb=ListIdentifiers&metadataPrefix=oai_dc&set=journal:geo"
    )
    assert _ids(doc) == [_id(world["geo"])]
    for spec in ("journal:nope", "journal", "other:eco"):
        doc = await _oai(
            client, f"verb=ListIdentifiers&metadataPrefix=oai_dc&set={spec}"
        )
        assert _error(doc) == "noRecordsMatch"


@pytest.mark.parametrize(
    ("dates", "expected"),
    [
        ("from=2024-05-01T02:00:00Z", ["o2", "o3", "withdrawn", "geo"]),
        ("until=2024-05-01T01:00:00Z", ["full", "o1"]),  # until is inclusive
        ("from=2024-05-01T01:00:00Z&until=2024-05-01T03:00:00Z", ["o1", "o2", "o3"]),
        (
            "from=2024-05-01&until=2024-05-01",
            ["full", "o1", "o2", "o3", "withdrawn", "geo"],
        ),
        ("from=2024-05-02", None),
        ("until=2024-04-30", None),
    ],
)
async def test_from_and_until(client, world, dates, expected):
    named = {
        "full": world["full"],
        "withdrawn": world["withdrawn"],
        "geo": world["geo"],
    }
    named.update({f"o{n}": a for n, a in enumerate(world["others"], start=1)})
    doc = await _oai(client, f"verb=ListIdentifiers&metadataPrefix=oai_dc&{dates}")
    if expected is None:
        assert _error(doc) == "noRecordsMatch"
    else:
        assert _ids(doc) == [_id(named[n]) for n in expected]


async def test_earliest_datestamp_matches_the_data(client, world):
    doc = await _oai(client, "verb=Identify")
    earliest = _text(doc, "o:Identify/o:earliestDatestamp")
    listed = await _oai(client, "verb=ListIdentifiers&metadataPrefix=oai_dc")
    stamps = listed.xpath("//o:datestamp/text()", namespaces=NS)
    assert earliest == min(stamps) == "2024-05-01T00:00:00Z"


# ── Resumption tokens ─────────────────────────────────────────────────────


async def test_paging_returns_every_record_once(client, world, monkeypatch):
    monkeypatch.setattr(protocol, "PAGE_SIZE", 2)  # 5 records: 2.5 pages
    query = "verb=ListRecords&metadataPrefix=oai_dc&set=journal:eco"
    seen, cursors = [], []
    while True:
        doc = await _oai(client, query)
        seen += _ids(doc)
        token = doc.find("o:ListRecords/o:resumptionToken", NS)
        if token is None:
            break
        assert token.get("completeListSize") == "5"
        cursors.append(token.get("cursor"))
        if not token.text:
            break  # the last page carries an empty token
        assert token.get("expirationDate")
        query = f"verb=ListRecords&resumptionToken={token.text}"
    assert cursors == ["0", "2", "4"]
    assert len(seen) == len(set(seen)) == 5


async def test_a_token_keeps_the_original_arguments(client, world, monkeypatch):
    monkeypatch.setattr(protocol, "PAGE_SIZE", 2)
    first = await _oai(
        client, "verb=ListIdentifiers&metadataPrefix=oai_dc&set=journal:eco"
    )
    token = first.find("o:ListIdentifiers/o:resumptionToken", NS).text
    rest = await _oai(client, f"verb=ListIdentifiers&resumptionToken={token}")
    rest_ids = _ids(rest)
    while (t := rest.find("o:ListIdentifiers/o:resumptionToken", NS)).text:
        rest = await _oai(client, f"verb=ListIdentifiers&resumptionToken={t.text}")
        rest_ids += _ids(rest)
    assert _id(world["geo"]) not in rest_ids
    assert len(_ids(first) + rest_ids) == 5


async def test_forged_tampered_or_expired_tokens(client, world, monkeypatch):
    monkeypatch.setattr(protocol, "PAGE_SIZE", 2)
    doc = await _oai(client, "verb=ListIdentifiers&metadataPrefix=oai_dc")
    token = doc.find("o:ListIdentifiers/o:resumptionToken", NS).text
    body, _, signature = token.partition(".")
    with monkeypatch.context() as m:  # signed with another instance's key
        m.setattr(settings, "secret_key", "another-key")
        forged = protocol._make_token({"cursor": 0, "exp": "2999-01-01T00:00:00+00:00"})
    for bad in (
        "abc",
        f"{body}x.{signature}",
        f"{body}.{'0' * len(signature)}",
        forged,
    ):
        doc = await _oai(client, f"verb=ListIdentifiers&resumptionToken={bad}")
        assert _error(doc) == "badResumptionToken", bad

    monkeypatch.setattr(protocol, "TOKEN_LIFETIME", timedelta(seconds=-1))
    doc = await _oai(client, "verb=ListIdentifiers&metadataPrefix=oai_dc")
    expired = doc.find("o:ListIdentifiers/o:resumptionToken", NS).text
    doc = await _oai(client, f"verb=ListIdentifiers&resumptionToken={expired}")
    assert _error(doc) == "badResumptionToken"
