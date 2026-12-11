"""
The publishing run (SPEC-publishing; task PB10), over HTTP from a signed-off
manuscript to a withdrawn article:

1. the manager makes issue 1 and schedules the manuscript (SCHEDULED)
2. edits its metadata before publishing (no update event; updated_at moves)
3. with translation on: an Indonesian machine translation blocks the publish
   until it is approved; with AI off the translate route refuses
4. publishes issue 1 (the manuscript is PUBLISHED), then edits once more,
   which is an update with the changed fields
5. enters a back-issue article by hand into issue 2 and publishes it
6. signed out: the public API and the PDF serve both articles
7. withdraws the hand-entered one: 410 with a tombstone, the PDF goes, the
   editorial one is untouched

After each step the new `publishing.*` events (ids only) and `updated_at`
are checked. Runs twice: AI off, and translation on through the fake
provider. Storage is a dict; the world comes from the publishing tests.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core.config import settings
from app.models import Article
from app.models.domain_event import DomainEvent
from app.models.manuscript import Manuscript
from app.services.storage_service import StorageService

from .. import test_publishing_articles as _pb2
from .. import test_publishing_translation as _pb8

world, client, ready, stored, fake = (
    _pb2.world,
    _pb2.client,
    _pb2.ready,
    _pb2.stored,
    _pb8.fake,
)
EDITORIAL_PDF = b"%PDF-1.4 the editorial galley"


@pytest.fixture(autouse=True)
def readable(monkeypatch, stored):
    """Reading back what was stored; the editorial galley was made directly."""

    def open_object(self, key):
        data = stored.get(key, EDITORIAL_PDF)
        return iter([data]), len(data)

    monkeypatch.setattr(StorageService, "open_object", open_object)


class Run:
    def __init__(self, world, client, db):
        self.w, self.client, self.db = world, client, db
        self.events: Counter = Counter()

    async def call(self, method, url, expect=200, **kw):
        r = await self.client.request(method, url, **kw)
        assert r.status_code == expect, (method, url, r.text)
        return r

    async def state(self):
        return await self.db.scalar(
            select(Manuscript.editorial_state).where(Manuscript.id == self.w.m.id)
        )

    async def check(self, events):
        """Exactly these new publishing events since the last check, ids only."""
        found = await self.db.execute(
            select(DomainEvent).where(DomainEvent.type.like("publishing.%"))
        )
        rows = list(found.scalars())
        for e in rows:  # events R1: ids, and field names for an update
            for v in e.payload.values():
                assert isinstance(v, str) or all(isinstance(x, str) for x in v), e.type
        now = Counter(e.type for e in rows)
        assert now - self.events == Counter(events), now - self.events
        self.events = now

    async def backdate(self, article_id):
        """Push updated_at into the past, so a bump is visible."""
        before = (
            await self.db.scalar(
                select(Article.updated_at).where(Article.id == article_id)
            )
        ) - timedelta(days=1)
        await self.db.execute(
            update(Article).where(Article.id == article_id).values(updated_at=before)
        )
        await self.db.commit()
        return before

    async def stamp(self, article_id):
        return await self.db.scalar(
            select(Article.updated_at)
            .where(Article.id == article_id)
            .execution_options(populate_existing=True)
        )


@pytest.mark.parametrize("mode", ["ai_off", "translation"])
async def test_publishing_run(ready, client, db_session, monkeypatch, fake, mode):
    w = ready
    run = Run(w, client, db_session)
    # The same journal both times (Indonesian as another language, the
    # assistant allowed); only the instance's AI switch differs
    await _pb8._allow(db_session, w.journal, monkeypatch)
    monkeypatch.setattr(settings, "feature_ai_reviewer", mode == "translation")

    # 1. Issue 1, the manuscript scheduled into it
    issue1 = (
        await run.call(
            "POST",
            f"/journals/{w.journal.id}/issues",
            201,
            json={"volume": 1, "number": "1", "year": 2026},
        )
    ).json()["id"]
    editorial = uuid.UUID(
        (
            await run.call(
                "POST",
                f"/issues/{issue1}/articles",
                201,
                json={"manuscript_id": str(w.m.id)},
            )
        ).json()["id"]
    )
    assert await run.state() == "SCHEDULED"
    await run.check(["publishing.article.scheduled"])

    # 2. Metadata edited before publishing: no event, the datestamp moves
    before = await run.backdate(editorial)
    await run.call(
        "PUT",
        f"/articles/{editorial}",
        json={
            "texts": [
                {
                    "language": "en",
                    "title": "Soil carbon under winter cover crops",
                    "abstract": "We measured soil carbon over three winters.",
                    "keywords": ["soil", "carbon"],
                }
            ],
            "first_page": "1",
            "last_page": "12",
        },
    )
    assert await run.stamp(editorial) > before
    await run.check([])

    # 3. Translation: blocks the publish until approved; AI off refuses it
    translate = f"/articles/{editorial}/translations"
    if mode == "translation":
        r = await run.call("POST", translate, json={"language": "id"})
        assert (r.json()["machine_translated"], r.json()["approved_at"]) == (
            True,
            None,
        )
        check = (await run.call("GET", f"/issues/{issue1}/publish-check")).json()
        assert check["articles"][0]["missing"] == ["translation_approved"]
        await run.call("POST", f"/issues/{issue1}/publish", 422)
        await run.call("POST", f"/articles/{editorial}/texts/id/approve")
    else:
        await run.call("POST", translate, 403, json={"language": "id"})
    await run.check([])
    assert (await run.call("GET", f"/issues/{issue1}/publish-check")).json()["ready"]

    # 4. Issue 1 published; an edit afterwards is an update
    before = await run.backdate(editorial)
    r = await run.call("POST", f"/issues/{issue1}/publish")
    assert r.json()["status"] == "PUBLISHED"
    assert await run.state() == "PUBLISHED"
    assert await run.stamp(editorial) > before
    await run.check(["publishing.article.published", "publishing.issue.published"])
    before = await run.backdate(editorial)
    await run.call("PUT", f"/articles/{editorial}", json={"article_type": "Article"})
    assert await run.stamp(editorial) > before
    await run.check(["publishing.article.updated"])
    [ev] = (
        await db_session.execute(
            select(DomainEvent).where(DomainEvent.type == "publishing.article.updated")
        )
    ).scalars()
    assert ev.payload == {"article_id": str(editorial), "fields": ["article_type"]}

    # 5. A back-issue article entered by hand into issue 2, published
    issue2 = (
        await run.call(
            "POST",
            f"/journals/{w.journal.id}/issues",
            201,
            json={"volume": 1, "number": "2", "year": 2026},
        )
    ).json()["id"]
    manual = uuid.UUID(
        (
            await run.call(
                "POST",
                f"/journals/{w.journal.id}/articles",
                201,
                data=_pb2._manual(issue2),
                files={"file": ("old.pdf", _pb2._pdf(), "application/pdf")},
            )
        ).json()["id"]
    )
    await run.check(["publishing.article.scheduled"])
    await run.call("POST", f"/issues/{issue2}/publish")
    await run.check(["publishing.article.published", "publishing.issue.published"])

    # 6. Signed out, the public API and the PDF serve both
    w.current = None
    base = f"/public/journals/{w.journal.short_name}"
    issues = (await run.call("GET", f"{base}/issues")).json()
    assert sorted(i["number"] for i in issues) == ["1", "2"]
    a = (await run.call("GET", f"{base}/articles/{editorial}")).json()
    titles = {t["language"]: t["title"] for t in a["texts"]}
    assert titles["en"] == "Soil carbon under winter cover crops"
    if mode == "translation":
        assert titles["id"] == _pb8.ANSWER["title"]
    else:
        assert set(titles) == {"en"}
    assert (await run.call("GET", f"{base}/articles/{manual}")).json()["status"] == (
        "PUBLISHED"
    )
    pdf = await run.call("GET", f"{base}/articles/{editorial}/pdf")
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content == EDITORIAL_PDF
    pdf = await run.call("GET", f"{base}/articles/{manual}/pdf")
    assert pdf.content.startswith(b"%PDF")

    # 7. The hand-entered one withdrawn: a tombstone, no PDF
    w.current = w.manager
    before = await run.backdate(manual)
    await run.call(
        "POST", f"/articles/{manual}/withdraw", json={"reason": "Duplicate publication"}
    )
    assert await run.stamp(manual) > before
    await run.check(["publishing.article.withdrawn"])
    w.current = None
    r = await run.call("GET", f"{base}/articles/{manual}", 410)
    tomb = r.json()["tombstone"]
    assert (tomb["title"], tomb["withdrawn_reason"]) == (
        "A back-issue paper",
        "Duplicate publication",
    )
    await run.call("GET", f"{base}/articles/{manual}/pdf", 410)
    await run.call("GET", f"{base}/articles/{editorial}")
    toc = (await run.call("GET", f"{base}/issues/{issue2}")).json()
    assert [x["status"] for x in toc["articles"]] == ["WITHDRAWN"]
    assert await run.state() == "PUBLISHED"
