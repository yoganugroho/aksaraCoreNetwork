"""
OAI-PMH protocol skeleton (task X6): request parsing, the error codes, and
the verbs without records. Every response is checked against the vendored
OAI-PMH 2.0 XSD. Real database (create_all); articles are inserted directly.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from lxml import etree

from app.core.config import Settings, settings
from app.core.database import get_db
from app.indexing.oai.protocol import oai_identifier
from app.main import create_app
from app.models.journal import Journal
from app.models.publishing import Article, Issue

SCHEMAS = Path(__file__).parent / "schemas" / "oai"
NS = {"o": "http://www.openarchives.org/OAI/2.0/"}
HOST = "journals.example.org"
EARLY = datetime(2024, 3, 1, 8, 30, tzinfo=UTC)


def _schema() -> etree.XMLSchema:
    # The Identify description is checked strictly, so load its schema too
    wrapper = f"""<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
      <xs:import namespace="http://www.openarchives.org/OAI/2.0/"
                 schemaLocation="{(SCHEMAS / "OAI-PMH-2.0.xsd").as_uri()}"/>
      <xs:import namespace="http://www.openarchives.org/OAI/2.0/oai-identifier"
                 schemaLocation="{(SCHEMAS / "oai-identifier-2.0.xsd").as_uri()}"/>
      <xs:import namespace="http://www.openarchives.org/OAI/2.0/oai_dc/"
                 schemaLocation="{(SCHEMAS / "oai_dc-2.0.xsd").as_uri()}"/>
    </xs:schema>"""
    return etree.XMLSchema(etree.fromstring(wrapper.encode()))


SCHEMA = _schema()


@pytest.fixture(autouse=True)
def oai_on(monkeypatch):
    monkeypatch.setattr(settings, "feature_oai_pmh", True)
    monkeypatch.setattr(settings, "public_web_url", f"https://{HOST}")
    monkeypatch.setattr(settings, "oai_admin_email", "oai@example.org")


@pytest.fixture
async def client(db_session):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://api.test"
    ) as ac:
        yield ac


def _journal(short_name, name):
    return Journal(name=name, short_name=short_name)


@pytest.fixture
async def world(db_session):
    """eco: one published and one withdrawn article; geo: only a scheduled one."""
    eco, geo = _journal("eco", "Journal of Ecology"), _journal("geo", "Geo Letters")
    db_session.add_all([eco, geo])
    await db_session.flush()
    issues = [Issue(journal_id=j.id, year=2024) for j in (eco, geo)]
    db_session.add_all(issues)
    await db_session.flush()
    published = Article(
        journal_id=eco.id,
        issue_id=issues[0].id,
        source="MANUAL",
        status="PUBLISHED",
        published_at=EARLY,
        updated_at=EARLY,
    )
    withdrawn = Article(
        journal_id=eco.id,
        issue_id=issues[0].id,
        source="MANUAL",
        status="WITHDRAWN",
        published_at=EARLY,
        withdrawn_at=EARLY,
        withdrawn_reason="Duplicate",
    )
    scheduled = Article(
        journal_id=geo.id,
        issue_id=issues[1].id,
        source="MANUAL",
        status="SCHEDULED",
        updated_at=datetime(2020, 1, 1, tzinfo=UTC),
    )
    db_session.add_all([published, withdrawn, scheduled])
    await db_session.commit()
    return {"published": published, "withdrawn": withdrawn, "scheduled": scheduled}


async def _oai(client, query="", method="GET"):
    if method == "POST":
        r = await client.post(
            "/oai",
            content=query,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    else:
        r = await client.get(f"/oai?{query}")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/xml")
    assert r.content.startswith(b"<?xml")
    doc = etree.fromstring(r.content)
    SCHEMA.assertValid(doc)
    return doc


def _text(doc, path):
    return doc.findtext(path, namespaces=NS)


def _error(doc):
    [err] = doc.findall("o:error", NS)
    return err.get("code")


# ── Identify ──────────────────────────────────────────────────────────────


async def test_identify(client, world):
    doc = await _oai(client, "verb=Identify")
    assert _text(doc, "o:request") == "http://api.test/oai"
    assert doc.find("o:request", NS).get("verb") == "Identify"
    ident = "o:Identify/o:"
    assert _text(doc, ident + "baseURL") == "http://api.test/oai"
    assert _text(doc, ident + "protocolVersion") == "2.0"
    assert _text(doc, ident + "adminEmail") == "oai@example.org"
    # The earliest public article; the scheduled one (2020) doesn't count
    assert _text(doc, ident + "earliestDatestamp") == "2024-03-01T08:30:00Z"
    assert _text(doc, ident + "deletedRecord") == "persistent"
    assert _text(doc, ident + "granularity") == "YYYY-MM-DDThh:mm:ssZ"
    desc = "o:Identify/o:description/i:oai-identifier/i:"
    ns = {**NS, "i": "http://www.openarchives.org/OAI/2.0/oai-identifier"}
    assert doc.findtext(desc + "repositoryIdentifier", namespaces=ns) == HOST
    assert doc.findtext(desc + "sampleIdentifier", namespaces=ns).startswith(
        f"oai:{HOST}:article/"
    )


async def test_identify_with_no_articles_and_a_localhost_url(
    client, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "public_web_url", "http://localhost:3001")
    doc = await _oai(client, "verb=Identify")
    assert _text(doc, "o:Identify/o:earliestDatestamp") == "1970-01-01T00:00:00Z"
    # "localhost" isn't a valid repositoryIdentifier, so no description
    assert doc.find("o:Identify/o:description", NS) is None


async def test_post_works_like_get(client, world):
    doc = await _oai(client, "verb=Identify", method="POST")
    assert _text(doc, "o:Identify/o:protocolVersion") == "2.0"
    doc = await _oai(client, "verb=Nope", method="POST")
    assert _error(doc) == "badVerb"


# ── ListMetadataFormats ───────────────────────────────────────────────────


async def test_list_metadata_formats(client, world):
    doc = await _oai(client, "verb=ListMetadataFormats")
    prefixes = doc.xpath("//o:metadataPrefix/text()", namespaces=NS)
    assert prefixes == ["oai_dc"]


async def test_list_metadata_formats_for_an_item(client, world):
    for name in ("published", "withdrawn"):
        ident = oai_identifier(world[name].id)
        doc = await _oai(client, f"verb=ListMetadataFormats&identifier={ident}")
        assert doc.find("o:ListMetadataFormats", NS) is not None
    for ident in (
        oai_identifier(world["scheduled"].id),
        f"oai:other.example.org:article/{world['published'].id}",
        f"oai:{HOST}:article/not-a-uuid",
    ):
        doc = await _oai(client, f"verb=ListMetadataFormats&identifier={ident}")
        assert _error(doc) == "idDoesNotExist"


# ── ListSets ──────────────────────────────────────────────────────────────


async def test_list_sets_has_journals_with_public_articles(client, world):
    doc = await _oai(client, "verb=ListSets")
    assert doc.xpath("//o:setSpec/text()", namespaces=NS) == ["journal:eco"]
    assert doc.xpath("//o:setName/text()", namespaces=NS) == ["Journal of Ecology"]


async def test_list_sets_without_public_articles(client, db_session):
    doc = await _oai(client, "verb=ListSets")
    assert _error(doc) == "noSetHierarchy"


# ── Errors ────────────────────────────────────────────────────────────────

ERRORS = [
    ("", "badVerb"),
    ("verb=Explode", "badVerb"),
    ("verb=Identify&verb=Identify", "badVerb"),
    ("verb=Identify&extra=1", "badArgument"),
    ("verb=ListMetadataFormats&metadataPrefix=oai_dc", "badArgument"),
    ("verb=GetRecord&metadataPrefix=oai_dc", "badArgument"),
    (
        "verb=GetRecord&identifier=x&metadataPrefix=oai_dc&metadataPrefix=oai_dc",
        "badArgument",
    ),
    ("verb=ListRecords", "badArgument"),
    ("verb=ListIdentifiers&set=journal:eco", "badArgument"),
    ("verb=ListRecords&metadataPrefix=oai_dc&resumptionToken=abc", "badArgument"),
    ("verb=ListRecords&metadataPrefix=oai_dc&from=2024-13-45", "badArgument"),
    ("verb=ListRecords&metadataPrefix=oai_dc&from=yesterday", "badArgument"),
    (
        "verb=ListRecords&metadataPrefix=oai_dc&from=2024-01-01&until=2024-02-01T00:00:00Z",
        "badArgument",
    ),
    (
        "verb=ListRecords&metadataPrefix=oai_dc&from=2024-02-01&until=2024-01-01",
        "badArgument",
    ),
    ("verb=ListRecords&metadataPrefix=marc21", "cannotDisseminateFormat"),
    ("verb=ListIdentifiers&metadataPrefix=marc21", "cannotDisseminateFormat"),
    ("verb=GetRecord&identifier=x&metadataPrefix=marc21", "cannotDisseminateFormat"),
    ("verb=ListSets&resumptionToken=abc", "badResumptionToken"),
    ("verb=ListRecords&resumptionToken=abc", "badResumptionToken"),
]


@pytest.mark.parametrize(("query", "code"), ERRORS)
async def test_error_codes(client, world, query, code):
    doc = await _oai(client, query)
    assert _error(doc) == code
    request = doc.find("o:request", NS)
    assert request.text == "http://api.test/oai"
    if code in ("badVerb", "badArgument"):
        assert dict(request.attrib) == {}  # the protocol forbids echoing them


async def test_other_errors_echo_the_request(client, world):
    query = "verb=ListRecords&metadataPrefix=oai_dc&from=2030-01-01&until=2030-12-31"
    doc = await _oai(client, query)
    assert _error(doc) == "noRecordsMatch"
    assert doc.find("o:request", NS).get("from") == "2030-01-01"


async def test_on_by_default(client, monkeypatch):
    # X8: with FEATURE_OAI_PMH unset the endpoint answers
    monkeypatch.delenv("FEATURE_OAI_PMH", raising=False)
    default = Settings(_env_file=None).feature_oai_pmh
    assert default is True
    monkeypatch.setattr(settings, "feature_oai_pmh", default)
    resp = await client.get("/oai?verb=Identify")
    assert resp.status_code == 200
    assert resp.text.startswith("<?xml")


async def test_flag_off_is_404(client, monkeypatch):
    monkeypatch.setattr(settings, "feature_oai_pmh", False)
    assert (await client.get("/oai?verb=Identify")).status_code == 404
    assert (await client.post("/oai", content="verb=Identify")).status_code == 404
