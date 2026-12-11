"""
JATS front-matter export and the `jats` OAI-PMH format (task X15). Output
is checked against the vendored JATS Publishing 1.4 XSD. Builds on the X7
world (published, withdrawn and scheduled articles inserted directly).
"""

import copy
from pathlib import Path

import pytest
from lxml import etree
from sqlalchemy import select

from app.core.config import settings
from app.indexing import jats
from app.indexing.oai.protocol import oai_identifier
from app.models.publishing import ArticleContributor, ArticleContributorAffiliation

from . import test_oai_records as _x7
from .test_oai_protocol import NS, SCHEMAS, client, oai_on

world = _x7.world
__all__ = ["client", "oai_on"]

JATS_XSD = Path(__file__).parent / "schemas" / "jats-publishing-1.4"
JATS_SCHEMA = etree.XMLSchema(
    etree.parse(str(JATS_XSD / "JATS-journalpublishing1-4.xsd"))
)
X = {
    "xlink": "http://www.w3.org/1999/xlink",
    "ali": "http://www.niso.org/schemas/ali/1.0/",
}


@pytest.fixture(autouse=True)
def jats_on(monkeypatch):
    monkeypatch.setattr(settings, "feature_jats_export", True)


@pytest.fixture
async def described(world, db_session):
    """The full article's first author gets two affiliations, one with a ROR id."""
    full = world["full"]
    contributors = (
        await db_session.scalars(
            select(ArticleContributor)
            .where(ArticleContributor.article_id == full.id)
            .order_by(ArticleContributor.position)
        )
    ).all()
    for n, (name, ror) in enumerate(
        [("Soil Lab", "05dxps055"), ("Field Station", None)]
    ):
        db_session.add(
            ArticleContributorAffiliation(
                contributor_id=contributors[0].id,
                position=n + 1,
                name=name,
                ror_id=ror,
            )
        )
    await db_session.commit()
    return world


def _url(article):
    return f"/public/journals/eco/articles/{article.id}/jats.xml"


async def _download(client, article):
    r = await client.get(_url(article))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/xml")
    assert r.content.startswith(b"<?xml")
    doc = etree.fromstring(r.content)
    JATS_SCHEMA.assertValid(doc)
    return doc


def _texts(doc, path):
    return doc.xpath(f"{path}/text()", namespaces=X)


# ── The download ──────────────────────────────────────────────────────────


async def test_front_matter_of_a_full_article(client, described):
    full = described["full"]
    doc = await _download(client, full)
    assert doc.tag == "article" and doc.get("dtd-version") == "1.4"
    assert doc.get("{http://www.w3.org/XML/1998/namespace}lang") == "en"
    assert doc.find("body") is None  # front matter only

    jm = "/article/front/journal-meta"
    assert _texts(doc, f"{jm}/journal-id") == ["eco"]
    assert _texts(doc, f"{jm}/journal-title-group/journal-title") == [
        "Journal of Ecology & Soil"
    ]
    assert doc.xpath(f"{jm}/issn/@publication-format") == ["electronic"]
    assert _texts(doc, f"{jm}/publisher/publisher-name") == ["Eco Press"]

    am = "/article/front/article-meta"
    assert _texts(doc, f"{am}/article-id") == [str(full.id), "10.5555/eco.1"]
    assert _texts(doc, f"{am}/title-group/article-title") == ["Soil <carbon> & roots"]
    # The approved Indonesian text is a translation; the unapproved French never
    assert _texts(doc, f"{am}/title-group/trans-title-group/trans-title") == [
        "Karbon tanah"
    ]
    assert _texts(doc, f"{am}/abstract/p") == ["Cover crops add carbon."]
    assert _texts(doc, f"{am}/trans-abstract/p") == ["Tanaman penutup."]
    assert _texts(doc, f"{am}/kwd-group/kwd") == ["soil", "carbon", "tanah"]
    assert (_texts(doc, f"{am}/volume"), _texts(doc, f"{am}/issue")) == (["3"], ["2"])
    assert (_texts(doc, f"{am}/fpage"), _texts(doc, f"{am}/lpage")) == (["10"], ["19"])
    assert _texts(doc, f"{am}/pub-date/year") == ["2024"]
    license_url = "https://creativecommons.org/licenses/by/4.0/"
    assert doc.xpath(f"{am}/permissions/license/@xlink:href", namespaces=X) == [
        license_url
    ]
    assert _texts(doc, f"{am}/permissions/license/ali:license_ref") == [license_url]

    first, second = doc.xpath(f"{am}/contrib-group/contrib")
    assert first.findtext("name/surname") == "Núñez"
    assert first.findtext("name/given-names") == "Ana"
    assert first.findtext("contrib-id") == "https://orcid.org/0000-0002-1825-0097"
    assert first.find("contrib-id").get("authenticated") == "false"
    assert second.findtext("string-name") == "Tanaka Hiro"
    rids = [x.get("rid") for x in first.findall("xref")]
    affs = doc.xpath(f"{am}/contrib-group/aff")
    assert [a.get("id") for a in affs] == rids == ["aff1", "aff2"]
    assert (
        affs[0].findtext("institution-wrap/institution-id")
        == "https://ror.org/05dxps055"
    )


async def test_a_sparse_article_with_an_article_number(client, world, db_session):
    other = world["others"][0]
    other.article_number = "e1042"
    await db_session.commit()
    doc = await _download(client, other)
    assert _texts(doc, "//elocation-id") == ["e1042"]
    assert doc.find(".//fpage") is None


async def test_what_isnt_public_and_the_flag(client, world, monkeypatch):
    assert (await client.get(_url(world["withdrawn"]))).status_code == 410
    assert (await client.get(_url(world["scheduled"]))).status_code == 404
    monkeypatch.setattr(settings, "feature_jats_export", False)
    assert (await client.get(_url(world["full"]))).status_code == 404


# ── The `jats` OAI-PMH format ─────────────────────────────────────────────


@pytest.fixture(scope="module")
def envelope_schema(tmp_path_factory):
    """OAI-PMH strictly validates <metadata> content, so the JATS namespace
    gets a stub here; the article itself is checked with the real JATS XSD."""
    stub = tmp_path_factory.mktemp("jats") / "stub.xsd"
    stub.write_text(f"""<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"
        targetNamespace="{jats.NAMESPACE}">
      <xs:element name="article"><xs:complexType><xs:sequence>
        <xs:any processContents="skip" minOccurs="0" maxOccurs="unbounded"/>
      </xs:sequence><xs:anyAttribute processContents="skip"/></xs:complexType></xs:element>
    </xs:schema>""")
    wrapper = f"""<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
      <xs:import namespace="http://www.openarchives.org/OAI/2.0/"
                 schemaLocation="{(SCHEMAS / "OAI-PMH-2.0.xsd").as_uri()}"/>
      <xs:import namespace="{jats.NAMESPACE}" schemaLocation="{stub.as_uri()}"/>
    </xs:schema>"""
    return etree.XMLSchema(etree.fromstring(wrapper.encode()))


def _without_namespace(element):
    plain = copy.deepcopy(element)
    for el in plain.iter():
        if isinstance(el.tag, str) and el.tag.startswith(f"{{{jats.NAMESPACE}}}"):
            el.tag = el.tag.split("}", 1)[1]
    etree.cleanup_namespaces(plain)
    return etree.fromstring(etree.tostring(plain))


async def test_list_metadata_formats_has_jats_only_when_on(client, world, monkeypatch):
    r = await client.get("/oai?verb=ListMetadataFormats")
    doc = etree.fromstring(r.content)
    assert doc.xpath("//o:metadataPrefix/text()", namespaces=NS) == ["oai_dc", "jats"]
    assert jats.NAMESPACE in doc.xpath("//o:metadataNamespace/text()", namespaces=NS)
    monkeypatch.setattr(settings, "feature_jats_export", False)
    r = await client.get("/oai?verb=ListMetadataFormats")
    assert b"<metadataPrefix>jats<" not in r.content
    r = await client.get(
        f"/oai?verb=GetRecord&identifier={oai_identifier(world['full'].id)}"
        "&metadataPrefix=jats"
    )
    assert b'code="cannotDisseminateFormat"' in r.content


async def test_get_record_in_jats(client, described, envelope_schema):
    ident = oai_identifier(described["full"].id)
    r = await client.get(f"/oai?verb=GetRecord&identifier={ident}&metadataPrefix=jats")
    doc = etree.fromstring(r.content)
    envelope_schema.assertValid(doc)
    [article] = doc.xpath("//o:metadata/*", namespaces=NS)
    assert article.tag == f"{{{jats.NAMESPACE}}}article"
    plain = _without_namespace(article)
    JATS_SCHEMA.assertValid(plain)
    assert plain.findtext("front/article-meta/title-group/article-title") == (
        "Soil <carbon> & roots"
    )


async def test_list_records_in_jats(client, world, envelope_schema):
    r = await client.get("/oai?verb=ListRecords&metadataPrefix=jats&set=journal:eco")
    doc = etree.fromstring(r.content)
    envelope_schema.assertValid(doc)
    articles = doc.xpath("//o:metadata/*", namespaces=NS)
    assert len(articles) == 4  # the withdrawn one is a deleted record
    for article in articles:
        JATS_SCHEMA.assertValid(_without_namespace(article))


async def test_jats_needs_the_journals_issn(client, world):
    """geo has no ISSN; JATS Publishing requires one in <journal-meta>."""
    geo = world["geo"]
    r = await client.get(f"/public/journals/geo/articles/{geo.id}/jats.xml")
    assert r.status_code == 404
    assert "ISSN" in r.text
    r = await client.get(
        f"/oai?verb=GetRecord&identifier={oai_identifier(geo.id)}&metadataPrefix=jats"
    )
    assert b'code="cannotDisseminateFormat"' in r.content
    doc = etree.fromstring(
        (await client.get("/oai?verb=ListIdentifiers&metadataPrefix=jats")).content
    )
    listed = doc.xpath("//o:header/o:identifier/text()", namespaces=NS)
    assert oai_identifier(geo.id) not in listed
    assert oai_identifier(world["full"].id) in listed
