"""
The field-by-field check and the run's end (tasks/ojs-import OI7;
SPEC-ojs-import R5, R6; criterion 1). Real database (create_all); storage
is faked. Builds on OI6's helpers.
"""

import pytest
from sqlalchemy import select, update

from app.models import Article, ArticleContributor, ArticleText, ImportItem
from app.models.domain_event import DomainEvent
from app.ojs_import import check, events
from tests.fixtures.ojs.build import write

from . import test_ojs_import_run as _oi6

world, client, ready, stored = _oi6.world, _oi6.client, _oi6.ready, _oi6.stored
_import, BASE = _oi6._import, _oi6.BASE


async def _item(db, ojs_id):
    return await db.scalar(select(ImportItem).where(ImportItem.ojs_id == ojs_id))


@pytest.mark.parametrize("version", ["3.2", "3.3", "3.4"])
async def test_the_fixture_has_no_differences(
    ready, db_session, stored, tmp_path, version
):
    w = ready
    path = write(tmp_path / "export.xml", version)
    run = await _import(db_session, w, path)
    assert run.status == "DONE", run.report.get("failure")
    result = run.report["check"]
    assert (result["checked"], result["with_differences"]) == (50, 0)
    assert result["differences"] == {}
    item = await _item(db_session, "105")
    assert item.check_result == {"differences": []}

    (event,) = (
        (
            await db_session.execute(
                select(DomainEvent).where(DomainEvent.type == events.RUN_FINISHED)
            )
        )
        .scalars()
        .all()
    )
    assert event.payload == {"run_id": str(run.id)}

    dois = run.report["dois"]
    assert "still lead to the old OJS pages" in dois["note"]
    assert len(dois["articles"]) == 50
    assert dois["articles"][0] == {
        "ojs_id": "101",
        "doi": "10.5555/acn.1",
        "ojs_url": f"{BASE}/article/view/101",
    }


async def test_a_tampered_field_is_the_one_difference(
    ready, db_session, stored, tmp_path
):
    w = ready
    path = write(tmp_path / "export.xml", "3.3")
    run = await _import(db_session, w, path)
    item = await _item(db_session, "105")
    await db_session.execute(
        update(ArticleText)
        .where(ArticleText.article_id == item.article_id, ArticleText.language == "id")
        .values(title="Diubah")
    )
    await db_session.execute(
        update(Article)
        .where(Article.id == item.article_id)
        # as silent damage would: without a new updated_at
        .values(first_page="7", updated_at=Article.updated_at)
    )
    other = await _item(db_session, "106")
    await db_session.execute(
        update(ArticleContributor)
        .where(
            ArticleContributor.article_id == other.article_id,
            ArticleContributor.position == 1,
        )
        .values(orcid_id=None)
    )
    await db_session.commit()

    result = await check.check_run(db_session, run.id, path)
    assert result["checked"] == 50 and result["with_differences"] == 2
    assert result["differences"]["105"] == [
        {"field": "first_page", "expected": "51", "found": "7"},
        {
            "field": "texts.id.title",
            "expected": "Artikel 5: tanah dan akar",
            "found": "Diubah",
        },
    ]
    assert result["differences"]["106"] == [
        {
            "field": "contributors.1.orcid",
            "expected": "0000-0002-1825-0097",
            "found": None,
        }
    ]
    await db_session.refresh(item)
    assert item.check_result["differences"][0]["field"] == "first_page"


async def test_a_missing_galley_is_a_difference(ready, db_session, stored, tmp_path):
    from app.models import ArticleGalley

    w = ready
    path = write(tmp_path / "export.xml", "3.3", issues=1, per_issue=3, extras=False)
    run = await _import(db_session, w, path)
    item = await _item(db_session, "102")
    link = await db_session.scalar(
        select(ArticleGalley).where(ArticleGalley.article_id == item.article_id)
    )
    await db_session.delete(link)
    await db_session.commit()
    result = await check.check_run(db_session, run.id, path)
    assert result["differences"] == {
        "102": [{"field": "galley", "expected": "a PDF", "found": None}]
    }


async def test_a_locally_edited_article_isnt_checked(
    ready, db_session, stored, tmp_path
):
    w = ready
    path = write(tmp_path / "export.xml", "3.3", issues=1, per_issue=3, extras=False)
    await _import(db_session, w, path)
    item = await _item(db_session, "102")
    await db_session.execute(
        update(Article).where(Article.id == item.article_id).values(last_page="1000")
    )
    await db_session.commit()
    again = await _import(db_session, w, path)
    assert again.report["check"]["checked"] == 2
    assert again.report["check"]["not_checked"] == [
        {"ojs_id": "102", "reason": "changed locally"}
    ]
