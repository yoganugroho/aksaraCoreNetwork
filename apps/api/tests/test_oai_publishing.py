"""
OAI-PMH over articles published through `publishing` (task X7): the record
validates with real data, and an edit that only changes a contributor moves
the article into a `from` harvest (publishing's `updated_at` contract). An
article's issue can't change once it is published (publishing R3), so the
contributor edit is the case to check. Builds on PB5's fixtures.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from app.indexing.oai.protocol import oai_identifier
from app.models import Article

from . import test_publishing_public as _pb5
from .test_oai_protocol import NS, _oai, oai_on

world, client, ready, stored, issue, published, readable = (
    _pb5.world,
    _pb5.client,
    _pb5.ready,
    _pb5.stored,
    _pb5.issue,
    _pb5.published,
    _pb5.readable,
)
__all__ = ["oai_on"]
PAST = datetime(2024, 1, 1, tzinfo=UTC)


def _ids(doc):
    return doc.xpath("//o:header/o:identifier/text()", namespaces=NS)


async def test_published_articles_are_harvested(published, client):
    w = published
    query = f"verb=ListRecords&metadataPrefix=oai_dc&set=journal:{w.journal.short_name}"
    doc = await _oai(client, query)
    assert set(_ids(doc)) == {oai_identifier(w.editorial), oai_identifier(w.manual)}
    titles = doc.xpath(
        "//dc:title/text()", namespaces={"dc": "http://purl.org/dc/elements/1.1/"}
    )
    assert "Soil carbon under cover crops" in titles


async def test_a_contributor_edit_moves_the_record_into_a_from_harvest(
    published, client, db_session
):
    w = published
    await db_session.execute(update(Article).values(updated_at=PAST))
    await db_session.commit()
    since = (datetime.now(UTC) - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    query = f"verb=ListIdentifiers&metadataPrefix=oai_dc&from={since}"
    doc = await _oai(client, query)
    assert doc.find("o:error", NS).get("code") == "noRecordsMatch"

    w.current = w.manager
    r = await client.put(
        f"/articles/{w.editorial}", json={"contributors": [{"display_name": "Solo"}]}
    )
    assert r.status_code == 200, r.text
    w.current = None
    assert _ids(await _oai(client, query)) == [oai_identifier(w.editorial)]
