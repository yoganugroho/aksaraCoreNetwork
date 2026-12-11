"""
Reading the AI ledger and recording dispositions (SPEC-ai-gateway R4; task G7).

- journal view: manager and editor-in-chief only, filters, monthly totals per
  assistant that equal the sum of the rows (criterion 7, second half)
- author view: its own field list; a reviewer's run shows no requester or
  output (criterion 7, first half)
- mine: personal-mode runs, plus jobs from before the ledger
- record_disposition(): only the disposition fields change, once per change
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.ai_gateway.ledger import record_disposition
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models import ActorType
from app.models.ai_job import AIJob, AIJobStatus, AIJobType
from app.models.ai_run import AIRun, AIRunStatus, Audience, Disposition
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.user import User

R = RoleEnum
OCT = datetime(2026, 10, 15, 12, tzinfo=UTC)
NOV = datetime(2026, 11, 3, 12, tzinfo=UTC)

AUTHOR_FIELDS = {"id", "assistant", "created_at", "provider", "model", "status"}


class World:
    pass


def _run(**fields):
    base = {
        "assistant": "REVIEW_ASSISTANT",
        "audience": Audience.AUTHOR,
        "requester_type": ActorType.USER,
        "provider": "openai",
        "model": "gpt-4o",
        "status": AIRunStatus.SUCCEEDED,
        "output": "secret model output",
    }
    return AIRun(**(base | fields))


@pytest.fixture
async def world(db_session):
    w = World()

    def user(name):
        return User(email=f"{name}@example.org", hashed_password="x", full_name=name)

    (
        w.manager,
        w.chief,
        w.associate,
        w.other_manager,
        w.admin,
        w.author,
        w.reviewer,
        w.stranger,
    ) = (
        user(n)
        for n in (
            "manager",
            "chief",
            "associate",
            "othermanager",
            "admin",
            "author",
            "reviewer",
            "stranger",
        )
    )
    w.journal = Journal(name="J", short_name="jj")
    w.other = Journal(name="Other", short_name="other")
    db_session.add_all(
        [
            w.manager,
            w.chief,
            w.associate,
            w.other_manager,
            w.admin,
            w.author,
            w.reviewer,
            w.stranger,
            w.journal,
            w.other,
        ]
    )
    await db_session.flush()

    def member(u, j, role):
        return JournalMembership(
            user_id=u.id, journal_id=j.id if j else None, role=role
        )

    db_session.add_all(
        [
            member(w.manager, w.journal, R.JOURNAL_MANAGER),
            member(w.chief, w.journal, R.EDITOR_IN_CHIEF),
            member(w.associate, w.journal, R.ASSOCIATE_EDITOR),
            member(w.other_manager, w.other, R.JOURNAL_MANAGER),
            member(w.admin, None, R.SUPER_ADMIN),
        ]
    )

    def manuscript(journal):
        return Manuscript(
            owner_id=w.author.id,
            journal_id=journal.id if journal else None,
            editorial_state="SUBMITTED" if journal else None,
            file_path="x",
            original_filename="x.pdf",
        )

    w.ms = manuscript(w.journal)
    w.other_ms = manuscript(w.other)
    w.personal = manuscript(None)
    db_session.add_all([w.ms, w.other_ms, w.personal])
    await db_session.flush()

    j = w.journal.id
    w.journal_runs = [
        _run(
            journal_id=j,
            manuscript_id=w.ms.id,
            requester_id=w.author.id,
            tokens_in=100,
            tokens_out=50,
            cost_usd=Decimal("0.010000"),
            created_at=OCT,
        ),
        _run(
            journal_id=j,
            manuscript_id=w.ms.id,
            requester_id=w.author.id,
            tokens_in=200,
            tokens_out=80,
            cost_usd=Decimal("0.020000"),
            created_at=NOV,
        ),
        # Unknown model: no cost
        _run(
            journal_id=j,
            manuscript_id=w.ms.id,
            requester_id=w.author.id,
            tokens_in=10,
            tokens_out=5,
            cost_usd=None,
            created_at=NOV,
        ),
        _run(
            journal_id=j,
            manuscript_id=w.ms.id,
            assistant="METADATA_EXTRACTION",
            requester_id=w.author.id,
            tokens_in=30,
            tokens_out=20,
            cost_usd=Decimal("0.003000"),
            created_at=NOV,
        ),
        # A reviewer used an assistant on the author's manuscript
        _run(
            journal_id=j,
            manuscript_id=w.ms.id,
            audience=Audience.REVIEWER,
            requester_id=w.reviewer.id,
            tokens_in=40,
            tokens_out=10,
            cost_usd=Decimal("0.004000"),
            created_at=NOV,
        ),
        _run(
            journal_id=j,
            manuscript_id=w.ms.id,
            status=AIRunStatus.REFUSED,
            reason="assistant-not-allowed",
            provider=None,
            model=None,
            output=None,
            requester_id=w.author.id,
            created_at=NOV,
        ),
    ]
    w.other_run = _run(
        journal_id=w.other.id,
        manuscript_id=w.other_ms.id,
        requester_id=w.author.id,
        created_at=NOV,
    )
    w.personal_run = _run(
        assistant="PERSONAL_REVIEW",
        audience=Audience.OWNER,
        manuscript_id=w.personal.id,
        requester_id=w.author.id,
        created_at=NOV,
    )
    # Someone else's personal run
    w.stranger_run = _run(
        assistant="PERSONAL_REVIEW",
        audience=Audience.OWNER,
        requester_id=w.stranger.id,
        created_at=NOV,
    )

    # Jobs: one from before the ledger (older than every row, no rows), and
    # one with ledger rows (not "before the ledger")
    w.old_job = AIJob(
        manuscript_id=w.personal.id,
        job_type=AIJobType.FULL_REVIEW,
        status=AIJobStatus.SUCCESS,
        provider="anthropic",
        model="claude-x",
        cost_tokens_input=1000,
        cost_tokens_output=500,
        created_at=datetime(2026, 9, 1, tzinfo=UTC),
    )
    w.new_job = AIJob(
        manuscript_id=w.personal.id,
        job_type=AIJobType.FULL_REVIEW,
        status=AIJobStatus.SUCCESS,
        created_at=NOV,
    )
    db_session.add_all([w.old_job, w.new_job])
    await db_session.flush()
    # Ledger rows never change after insert (the guard trigger), so the job
    # link is set before the rows go in
    w.personal_run.job_id = w.new_job.id
    db_session.add_all([*w.journal_runs, w.other_run, w.personal_run, w.stranger_run])
    await db_session.commit()
    w.current = w.manager
    return w


@pytest.fixture
async def client(world, db_session):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: world.current
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


def _journal_url(journal):
    return f"/journals/{journal.id}/ai-runs"


# ---------------------------------------------------------------- journal view


@pytest.mark.parametrize("who", ["manager", "chief", "admin"])
async def test_journal_ledger_readers(client, world, who):
    world.current = getattr(world, who)
    r = await client.get(_journal_url(world.journal))
    assert r.status_code == 200
    ids = {item["id"] for item in r.json()["items"]}
    assert ids == {str(x.id) for x in world.journal_runs}


@pytest.mark.parametrize("who", ["associate", "other_manager", "author", "reviewer"])
async def test_journal_ledger_others_forbidden(client, world, who):
    world.current = getattr(world, who)
    r = await client.get(_journal_url(world.journal))
    assert r.status_code == 403


async def test_journal_ledger_never_includes_output(client, world):
    r = await client.get(_journal_url(world.journal))
    assert "secret model output" not in r.text
    assert all("output" not in item for item in r.json()["items"])


async def test_journal_ledger_filters(client, world):
    url = _journal_url(world.journal)

    r = await client.get(url, params={"assistant": "METADATA_EXTRACTION"})
    assert len(r.json()["items"]) == 1

    r = await client.get(url, params={"status": "REFUSED"})
    assert [i["reason"] for i in r.json()["items"]] == ["assistant-not-allowed"]

    r = await client.get(url, params={"to": "2026-11-01T00:00:00Z"})
    assert [i["id"] for i in r.json()["items"]] == [str(world.journal_runs[0].id)]

    r = await client.get(url, params={"from": "2026-11-01T00:00:00Z"})
    assert len(r.json()["items"]) == 5

    r = await client.get(url, params={"manuscript_id": str(world.other_ms.id)})
    assert r.json()["items"] == []


async def test_journal_ledger_pages(client, world):
    url = _journal_url(world.journal)
    seen, before = [], None
    while True:
        params = {"limit": 2, **({"before": before} if before else {})}
        page = (await client.get(url, params=params)).json()
        seen += [i["id"] for i in page["items"]]
        before = page["next_cursor"]
        if before is None:
            break
    assert sorted(seen) == sorted(str(x.id) for x in world.journal_runs)
    assert len(seen) == len(set(seen))


async def test_monthly_totals_equal_the_sum_of_rows(client, world):
    body = (await client.get(_journal_url(world.journal), params={"limit": 1})).json()
    totals = {(t["month"], t["assistant"]): t for t in body["totals"]}

    expected = {}
    for run in world.journal_runs:
        key = (run.created_at.strftime("%Y-%m"), run.assistant)
        t = expected.setdefault(
            key,
            {"runs": 0, "tokens_in": 0, "tokens_out": 0, "cost": Decimal(0), "nc": 0},
        )
        t["runs"] += 1
        t["tokens_in"] += run.tokens_in or 0
        t["tokens_out"] += run.tokens_out or 0
        if run.cost_usd is None:
            t["nc"] += 1
        else:
            t["cost"] += run.cost_usd

    assert set(totals) == set(expected)
    for key, e in expected.items():
        t = totals[key]
        assert t["runs"] == e["runs"]
        assert t["tokens_in"] == e["tokens_in"]
        assert t["tokens_out"] == e["tokens_out"]
        assert Decimal(t["cost_usd"]) == e["cost"]
        assert t["runs_without_cost"] == e["nc"]


async def test_totals_follow_the_filters(client, world):
    body = (
        await client.get(
            _journal_url(world.journal), params={"assistant": "METADATA_EXTRACTION"}
        )
    ).json()
    assert [(t["month"], t["assistant"], t["runs"]) for t in body["totals"]] == [
        ("2026-11", "METADATA_EXTRACTION", 1)
    ]


# ----------------------------------------------------------------- author view


async def test_author_view_field_list(client, world):
    world.current = world.author
    r = await client.get(f"/manuscripts/{world.ms.id}/ai-runs")
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == len(world.journal_runs)
    for item in items:
        assert set(item) == AUTHOR_FIELDS


async def test_author_view_hides_the_reviewer(client, world):
    world.current = world.author
    r = await client.get(f"/manuscripts/{world.ms.id}/ai-runs")
    reviewer_run = world.journal_runs[4]
    item = next(i for i in r.json()["items"] if i["id"] == str(reviewer_run.id))
    assert set(item) == AUTHOR_FIELDS
    assert str(world.reviewer.id) not in r.text
    assert "secret model output" not in r.text


@pytest.mark.parametrize("who", ["stranger", "reviewer", "manager"])
async def test_author_view_is_the_authors_only(client, world, who):
    world.current = getattr(world, who)
    r = await client.get(f"/manuscripts/{world.ms.id}/ai-runs")
    assert r.status_code == 404


async def test_author_view_unknown_manuscript(client, world):
    world.current = world.author
    r = await client.get(f"/manuscripts/{uuid.uuid4()}/ai-runs")
    assert r.status_code == 404


# ------------------------------------------------------------------------ mine


async def test_mine_lists_personal_runs_only(client, world):
    world.current = world.author
    body = (await client.get("/ai-runs/mine")).json()
    assert [i["id"] for i in body["items"]] == [str(world.personal_run.id)]
    assert "secret model output" not in str(body)


async def test_mine_lists_jobs_from_before_the_ledger(client, world):
    world.current = world.author
    body = (await client.get("/ai-runs/mine")).json()
    assert body["before_ledger"] == [
        {
            "job_id": str(world.old_job.id),
            "manuscript_id": str(world.personal.id),
            "job_type": "FULL_REVIEW",
            "status": "SUCCESS",
            "provider": "anthropic",
            "model": "claude-x",
            "tokens_in": 1000,
            "tokens_out": 500,
            "created_at": body["before_ledger"][0]["created_at"],
            "before_ledger": True,
        }
    ]


async def test_mine_for_someone_else(client, world):
    world.current = world.stranger
    body = (await client.get("/ai-runs/mine")).json()
    assert [i["id"] for i in body["items"]] == [str(world.stranger_run.id)]
    assert body["before_ledger"] == []


# ----------------------------------------------------------------- disposition


async def _fresh(db_session, run_id):
    return (
        await db_session.execute(
            select(AIRun)
            .where(AIRun.id == run_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def test_record_disposition_sets_who_and_when(db_session, world):
    run = world.journal_runs[0]
    before = {c: getattr(run, c) for c in ("output", "tokens_in", "cost_usd")}

    changed = await record_disposition(
        db_session, run.id, Disposition.KEPT, by=world.chief.id
    )
    await db_session.commit()

    assert changed is True
    row = await _fresh(db_session, run.id)
    assert row.disposition == Disposition.KEPT
    assert row.disposition_by == world.chief.id
    assert row.disposition_at is not None
    assert {c: getattr(row, c) for c in before} == before


async def test_record_disposition_once_per_change(db_session, world):
    run = world.journal_runs[0]
    await record_disposition(db_session, run.id, Disposition.EDITED, by=world.chief.id)
    await db_session.commit()
    first = (await _fresh(db_session, run.id)).disposition_at

    again = await record_disposition(
        db_session, run.id, Disposition.EDITED, by=world.manager.id
    )
    await db_session.commit()
    row = await _fresh(db_session, run.id)
    assert again is False
    assert row.disposition_at == first
    assert row.disposition_by == world.chief.id

    changed = await record_disposition(
        db_session, run.id, Disposition.DISCARDED, by=world.manager.id
    )
    await db_session.commit()
    row = await _fresh(db_session, run.id)
    assert changed is True
    assert row.disposition == Disposition.DISCARDED
    assert row.disposition_by == world.manager.id


async def test_record_disposition_rejects_pending(db_session, world):
    with pytest.raises(ValueError):
        await record_disposition(
            db_session, world.journal_runs[0].id, Disposition.PENDING, by=world.chief.id
        )


async def test_record_disposition_unknown_run(db_session, world):
    with pytest.raises(LookupError):
        await record_disposition(
            db_session, uuid.uuid4(), Disposition.KEPT, by=world.chief.id
        )
