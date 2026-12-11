"""
The dry run and its report (tasks/ojs-import OI4; SPEC-ojs-import R1, R3,
R4; criterion 5). Real database (create_all). The export is the OI2
fixture; an earlier import is set up through publishing's import path (OI5)
with its import items written by hand, as the runner (OI6) will.
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.models import Article, ImportItem, ImportRun, Issue
from app.ojs_import import planner
from app.ojs_import.mapping import map_article, map_issue
from app.ojs_import.parser import parse
from app.publishing import service
from tests.fixtures.ojs.build import write

from . import test_publishing_articles as _pb2

world, client, ready, stored = _pb2.world, _pb2.client, _pb2.ready, _pb2.stored
BASE = "https://old.example.org/index.php/eco"


@pytest.fixture
def export_file(tmp_path):
    return write(tmp_path / "export.xml", "3.3")


async def _run(db, w, status="PARSING") -> ImportRun:
    run = ImportRun(
        journal_id=w.journal.id, file_key="k", status=status, created_by=w.manager.id
    )
    db.add(run)
    await db.commit()
    return run


async def _dry_run(db, w, path) -> dict:
    run = await _run(db, w)
    run = await planner.dry_run(db, run.id, path, ojs_base_url=BASE)
    assert run.status == "READY", run.report
    return run.report


def _articles(report):
    return {a["ojs_id"]: a for i in report["issues"] for a in i["articles"]}


def _kinds(entries):
    return [e["kind"] for e in entries]


async def _counts(db):
    return [
        await db.scalar(select(func.count()).select_from(t))
        for t in (Issue, Article, ImportItem)
    ]


# ── Against an empty journal ──────────────────────────────────────────────


async def test_a_dry_run_reports_and_writes_nothing(ready, db_session, export_file):
    w = ready
    before = await _counts(db_session)
    report = await _dry_run(db_session, w, export_file)
    assert await _counts(db_session) == before  # only the run's own row

    run = await db_session.scalar(select(ImportRun))
    assert (run.status, run.ojs_version) == ("READY", "3.3–3.4")
    assert report["can_confirm"] is True
    assert report["summary"] == {
        "issues": {"import": 5},
        "articles": {"import": 50},
        "problems": 0,
    }
    assert report["not_imported"]["unpublished_submission"] == 1
    assert report["not_imported"]["issue_cover"] == 5

    issue = report["issues"][0]
    assert (issue["ojs_id"], issue["action"], issue["volume"], issue["number"]) == (
        "1",
        "import",
        1,
        "1",
    )
    a = _articles(report)
    assert len(a) == 50
    first = a["101"]
    assert first["action"] == "import"
    assert first["title"] == "Article 1: soils & <roots> v2: A subtitle 1"
    assert first["doi"] == "10.5555/acn.1"
    assert first["ojs_url"] == f"{BASE}/article/view/101"
    # the journal has English only: Indonesian is imported anyway, and listed
    assert _kinds(first["warnings"]) == ["locale_not_in_journal"]
    assert "non_pdf_galley" in _kinds(a["102"]["warnings"])  # the HTML galley
    assert "orcid_dropped" in _kinds(a["107"]["warnings"])
    assert all(x["problems"] == [] for x in a.values())


async def test_an_ojs_2_4_export_dry_runs(ready, db_session, tmp_path):
    """The same planner, no OJS 2 branch (OI11): keys are DOIs, articles
    1–20 have no license (a gap to fill, OI12), the HTML galley is listed."""
    w = ready
    report = await _dry_run(db_session, w, write(tmp_path / "e.xml", "2.4"))
    run = await db_session.scalar(select(ImportRun))
    assert (run.ojs_version, report["format"]) == ("2.4.8", "ojs2")
    assert report["summary"] == {
        "issues": {"import": 5},
        "articles": {"import": 50},
        "problems": 0,
    }
    assert report["not_imported"]["unpublished_issue"] == 1
    assert report["not_imported"]["unpublished_submission"] == 1
    assert [i["ojs_id"] for i in report["issues"]][:2] == ["v1-n1-2021", "v1-n2-2021"]
    a = _articles(report)
    first = a["10.5555/acn.1"]
    assert first["title"] == "Article 1: soils & <roots>"
    assert "non_pdf_galley" in _kinds(first["warnings"])  # the HTML galley
    assert all(x["problems"] == [] for x in a.values())


async def test_a_bad_file_fails_the_run(ready, db_session, tmp_path):
    w = ready
    bad = tmp_path / "bad.xml"
    bad.write_text("<html><body>not OJS</body></html>")
    run = await _run(db_session, w)
    run = await planner.dry_run(db_session, run.id, bad)
    assert run.status == "FAILED"
    assert "root element is <html>" in run.report["error"]


async def test_only_a_parsing_run_is_dry_run(ready, db_session, export_file):
    run = await _run(db_session, ready, status="READY")
    with pytest.raises(ValueError, match="PARSING"):
        await planner.dry_run(db_session, run.id, export_file)


# ── Problems (block the confirm) ──────────────────────────────────────────


async def test_a_clashing_hand_made_issue_blocks(ready, db_session, export_file):
    w = ready
    db_session.add(Issue(journal_id=w.journal.id, volume=1, number="1", year=2026))
    await db_session.commit()
    report = await _dry_run(db_session, w, export_file)
    assert report["can_confirm"] is False
    issue = report["issues"][0]
    assert issue["action"] == "problem"
    assert _kinds(issue["problems"]) == ["issue_exists"]
    assert report["summary"]["problems"] == 1


async def test_a_doi_in_use_blocks(ready, db_session, stored, export_file):
    w = ready
    issue = await service.import_issue(
        db_session,
        w.journal.id,
        w.manager,
        {"volume": 9, "number": "9", "year": 2020, "title": None, "cover_date": None},
        None,
    )
    fields = {
        "texts": [{"language": "en", "title": "Someone else's"}],
        "doi": "10.5555/ACN.5",
    }
    await service.import_article(db_session, issue, w.manager, fields, None)
    await db_session.commit()
    report = await _dry_run(db_session, w, export_file)
    a5 = _articles(report)["105"]
    assert (a5["action"], _kinds(a5["problems"])) == ("problem", ["doi_taken"])
    assert report["can_confirm"] is False


async def test_problems_found_in_the_export_itself(ready, db_session, export_file):
    w = ready
    journal = w.journal
    with parse(export_file) as export:
        articles = export.issues[1].articles
        articles[0].titles = {}  # no title in any locale
        articles[1].titles = {"en_US": "x" * 501}  # too long for publishing
        articles[2].doi = articles[3].doi  # twice in this export
        report = await planner.plan(db_session, journal, export)
    a = _articles(report)
    assert _kinds(a[articles[0].ojs_id]["problems"]) == ["no_title"]
    assert _kinds(a[articles[1].ojs_id]["problems"]) == ["invalid"]
    assert _kinds(a[articles[2].ojs_id]["problems"]) == ["doi_twice"]
    assert _kinds(a[articles[3].ojs_id]["problems"]) == ["doi_twice"]
    assert report["summary"]["problems"] == 4


async def test_a_big_galley_is_a_warning(ready, db_session, export_file, monkeypatch):
    monkeypatch.setattr(planner, "GALLEY_LIMIT", 1000)  # the fixture's are 2 KB
    report = await _dry_run(db_session, ready, export_file)
    a = _articles(report)["101"]
    assert "galley_too_big" in _kinds(a["warnings"])
    assert report["can_confirm"] is True


async def test_no_pdf_galley_is_a_warning(ready, db_session, tmp_path):
    path = write(tmp_path / "e.xml", issues=1, per_issue=3, extras=False, fake_pdf=2)
    report = await _dry_run(db_session, ready, path)
    assert "no_pdf_galley" in _kinds(_articles(report)["102"]["warnings"])


# ── Against an earlier import (R4) ────────────────────────────────────────


async def _import_first_issue(db, w, path):
    """Issue 1 and its first three articles, as the runner would."""
    with parse(path) as export:
        parsed = export.issues[0]
        mapped = map_issue(parsed, primary="en")
        issue = await service.import_issue(
            db, w.journal.id, w.manager, mapped.fields, mapped.published_at
        )
        db.add(
            ImportItem(
                journal_id=w.journal.id,
                ojs_type="ISSUE",
                ojs_id=parsed.ojs_id,
                issue_id=issue.id,
            )
        )
        rows = {}
        for a in parsed.articles[:3]:
            m = map_article(a, primary="en")
            article = await service.import_article(
                db, issue, w.manager, m.fields, m.published_at
            )
            await db.flush()
            db.add(
                ImportItem(
                    journal_id=w.journal.id,
                    ojs_type="ARTICLE",
                    ojs_id=a.ojs_id,
                    article_id=article.id,
                    imported_updated_at=article.updated_at,
                )
            )
            rows[a.ojs_id] = article
    db.add(
        ImportItem(
            journal_id=w.journal.id,
            ojs_type="ARTICLE",
            ojs_id="999",
            article_id=rows["101"].id,
        )
    )
    await db.commit()
    return issue, rows


async def test_a_re_run(ready, db_session, stored, export_file):
    w = ready
    issue, rows = await _import_first_issue(db_session, w, export_file)
    # 102: edited here after the import
    later = datetime.now(UTC) + timedelta(minutes=5)
    await db_session.execute(
        update(Article).where(Article.id == rows["102"].id).values(updated_at=later)
    )
    # 103: the export has something else than what is stored
    await db_session.execute(
        update(Article).where(Article.id == rows["103"].id).values(last_page="99")
    )
    await db_session.execute(
        update(ImportItem)
        .where(ImportItem.article_id == rows["103"].id)
        .values(
            imported_updated_at=select(Article.updated_at)
            .where(Article.id == rows["103"].id)
            .scalar_subquery()
        )
    )
    await db_session.commit()

    report = await _dry_run(db_session, w, export_file)
    assert report["can_confirm"] is True  # its own DOIs and issue are no clash
    first = report["issues"][0]
    assert (first["action"], first["issue_id"]) == ("existing", str(issue.id))
    a = _articles(report)
    assert a["101"]["action"] == "unchanged"
    assert a["102"]["action"] == "changed_locally"
    assert "edited here" in a["102"]["reason"]
    assert (a["103"]["action"], a["103"]["changes"]) == ("update", ["last_page"])
    assert a["104"]["action"] == "import"
    assert report["missing"] == [{"ojs_type": "ARTICLE", "ojs_id": "999"}]
    assert report["summary"]["articles"] == {
        "unchanged": 1,
        "changed_locally": 1,
        "update": 1,
        "import": 47,
    }
    assert report["summary"]["issues"] == {"existing": 1, "import": 4}


async def test_dates_are_reported(ready, db_session, export_file):
    report = await _dry_run(db_session, ready, export_file)
    assert report["issues"][0]["published_at"] == str(date(2021, 1, 1))
    assert _articles(report)["101"]["published_at"] == "2021-02-15"
