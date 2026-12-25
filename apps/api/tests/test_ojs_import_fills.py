"""
Filling gaps before confirming (tasks/ojs-import OI12; SPEC-ojs-import R8;
criterion 9). Real database (create_all); storage is faked. The export is
the OI2 fixture without licenses (the OI11 2.4 fixture has articles
without one too; the 2.4 end-to-end fill is OI10's).
"""

import json
import uuid

import pytest
from sqlalchemy import select

from app.cli import ojs_import as cli
from app.core.config import settings
from app.models import (
    ArticleContributor,
    ArticleContributorAffiliation,
    ImportItem,
    ImportRun,
)
from app.ojs_import import planner, runner, runs
from app.publishing import public
from app.workers import import_tasks
from tests.fixtures.ojs.build import write

from . import test_ojs_import_cli as _cli
from . import test_publishing_articles as _pb2
from .queued_tasks import on_queued

world, client, ready, stored = _pb2.world, _pb2.client, _pb2.ready, _pb2.stored
storage = _cli.storage
CC_BY = "https://creativecommons.org/licenses/by/4.0/"
CC_BY_SA = "https://creativecommons.org/licenses/by-sa/4.0/"
SPLIT = "Institut Teknologi Bandung; Universitas Gadjah Mada"


@pytest.fixture
def queued(monkeypatch):
    sent = []
    on_queued(monkeypatch, import_tasks.dry_run, sent.append)
    monkeypatch.setattr(settings, "feature_ojs_importer", True)
    return sent


@pytest.fixture
def export_file(tmp_path):
    return write(tmp_path / "export.xml", "3.3", licenses=False)


async def _ready(db, w, path) -> uuid.UUID:
    run = ImportRun(journal_id=w.journal.id, file_key="k", created_by=w.manager.id)
    db.add(run)
    await db.commit()
    run_id = run.id
    await planner.dry_run(db, run_id, path)
    return run_id


async def _put(client, w, run_id, body):
    return await client.put(
        f"/journals/{w.journal.id}/imports/{run_id}/fills", json=body
    )


async def _refill(client, db, w, run_id, path, body) -> dict:
    r = await _put(client, w, run_id, body)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "PARSING"  # the planner runs again
    run = await planner.dry_run(db, run_id, path)
    assert run.status == "READY"
    return run.report


def _articles(report):
    return {a["ojs_id"]: a for i in report["issues"] for a in i["articles"]}


def _kinds(entries):
    return [e["kind"] for e in entries]


DEFAULTS = {
    "license_defaults": [{"from_year": 2020, "to_year": 2022, "license_url": CC_BY}]
}


async def test_a_license_default_fills_every_article(
    ready, client, db_session, export_file, queued
):
    w = ready
    run_id = await _ready(db_session, w, export_file)
    before = _articles((await db_session.get(ImportRun, run_id)).report)
    assert all("no_license" in _kinds(a["warnings"]) for a in before.values())

    report = await _refill(client, db_session, w, run_id, export_file, DEFAULTS)
    assert queued == [str(run_id)]
    after = _articles(report)
    for a in after.values():
        assert "no_license" not in _kinds(a["warnings"])  # settled
        (filled,) = a["filled"]
        assert filled["field"] == "license_url" and filled["value"] == CC_BY
        assert filled["source"] == "default"
        assert filled["by"] == str(w.manager.id) and filled["at"]
    run = await db_session.get(ImportRun, run_id)
    await db_session.refresh(run)
    assert run.fills["license_defaults"][0]["license_url"] == CC_BY


async def test_overrides_and_a_split(ready, client, db_session, export_file, queued):
    w = ready
    run_id = await _ready(db_session, w, export_file)
    body = {
        **DEFAULTS,
        "articles": {
            "105": {"license_url": CC_BY_SA, "article_type": "Review"},
            "102": {
                "affiliations": [
                    {"author": 2, "from": SPLIT, "into": SPLIT.split("; ")}
                ]
            },
            "104": {
                "affiliations": [{"author": 1, "from": "Not there", "into": ["A", "B"]}]
            },
        },
    }
    a = _articles(await _refill(client, db_session, w, run_id, export_file, body))
    assert [(f["field"], f["value"], f["source"]) for f in a["105"]["filled"]] == [
        ("license_url", CC_BY_SA, "article")
    ]
    # the export has a section for 105: its article type isn't replaced
    assert "fill_not_used" in _kinds(a["105"]["warnings"])
    split = [
        f for f in a["102"]["filled"] if f["field"] == "contributors.2.affiliations"
    ]
    assert split[0]["value"] == [
        "Institut Teknologi Bandung",
        "Universitas Gadjah Mada",
    ]
    assert "fill_not_used" in _kinds(a["104"]["warnings"])  # no such string


@pytest.mark.parametrize(
    "body",
    [
        {"articles": {"105": {"orcid": "0000-0002-1825-0097"}}},  # never filled
        {"articles": {"999": {"license_url": CC_BY}}},  # not in this export
        {
            "license_defaults": [
                {"from_year": 2022, "to_year": 2020, "license_url": CC_BY}
            ]
        },
        {
            "license_defaults": [
                {"from_year": 2020, "to_year": 2022, "license_url": "cc-by"}
            ]
        },
        {
            "articles": {
                "102": {"affiliations": [{"author": 2, "from": SPLIT, "into": ["One"]}]}
            }
        },
    ],
)
async def test_bad_fills_are_refused(
    ready, client, db_session, export_file, queued, body
):
    run_id = await _ready(db_session, ready, export_file)
    assert (await _put(client, ready, run_id, body)).status_code == 422
    assert queued == []


async def test_fills_lock_once_confirmed(
    ready, client, db_session, export_file, queued
):
    w = ready
    run_id = await _ready(db_session, w, export_file)
    await runner.confirm(db_session, w.journal.id, run_id, w.manager)
    assert (await _put(client, w, run_id, DEFAULTS)).status_code == 409
    w.current = w.handler
    assert (await _put(client, w, run_id, DEFAULTS)).status_code == 403


async def test_imported_with_fills_checked_and_applied_again(
    ready, client, db_session, stored, export_file, queued
):
    w = ready
    run_id = await _ready(db_session, w, export_file)
    body = {
        **DEFAULTS,
        "articles": {
            "105": {"license_url": CC_BY_SA},
            "102": {
                "affiliations": [
                    {"author": 2, "from": SPLIT, "into": SPLIT.split("; ")}
                ]
            },
        },
    }
    await _refill(client, db_session, w, run_id, export_file, body)
    await runner.confirm(db_session, w.journal.id, run_id, w.manager)
    run = await runner.run_import(db_session, run_id, export_file)
    assert run.status == "DONE", run.report.get("failure")
    assert run.report["check"]["with_differences"] == 0  # filled values expected

    items = {
        i.ojs_id: i
        for i in (await db_session.execute(select(ImportItem))).scalars()
        if i.ojs_type == "ARTICLE"
    }
    assert items["105"].fills["license_url"]["value"] == CC_BY_SA
    view = await public.article(
        db_session, w.journal.short_name, items["105"].article_id
    )
    assert view["license_url"] == CC_BY_SA
    second = await db_session.scalar(
        select(ArticleContributor.id).where(
            ArticleContributor.article_id == items["102"].article_id,
            ArticleContributor.position == 2,
        )
    )
    names = (
        (
            await db_session.execute(
                select(ArticleContributorAffiliation.name)
                .where(ArticleContributorAffiliation.contributor_id == second)
                .order_by(ArticleContributorAffiliation.position)
            )
        )
        .scalars()
        .all()
    )
    assert names == ["Institut Teknologi Bandung", "Universitas Gadjah Mada"]

    # a later run of the same export: the fills come along, nothing changes
    rerun = await runs.start(db_session, w.journal.id, w.manager, export_file)
    rerun = await planner.dry_run(db_session, rerun.id, export_file)
    assert rerun.fills["license_defaults"][0]["license_url"] == CC_BY
    assert rerun.report["summary"]["articles"] == {"unchanged": 50}


async def test_the_cli_takes_a_fills_file(
    ready, storage, export_file, tmp_path, capsys
):
    w = ready
    fills = tmp_path / "fills.json"
    fills.write_text(json.dumps(DEFAULTS))
    args = ["--journal", w.journal.short_name, "--as", w.manager.email]
    assert (
        await cli.run([*args, "--file", str(export_file), "--fills", str(fills)]) == 0
    )
    report = json.loads(capsys.readouterr().out)["report"]
    assert all(a["filled"] for a in _articles(report).values())
