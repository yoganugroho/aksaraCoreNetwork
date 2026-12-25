"""
Review rounds (SPEC-peer-review R1, task P2): start with the blind mode
frozen and a review copy requested, close (a reason when no review is in;
pending invitations lapse; accepted reviewers told), reopen, the "enough
reviews" notice, and who may do it. Real database (create_all); the
review-copy job is captured, not queued.
"""

import uuid
from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models import DomainEvent, Notification
from app.models.contributor import Contributor
from app.models.editor_assignment import EditorAssignment
from app.models.file import AnonStatus, File, FileComponent, FileStage
from app.models.journal import BlindMode, Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.review_assignment import ReviewAssignment
from app.models.review_round import ReviewRound
from app.models.user import User
from app.peer_review import rounds
from app.workers import file_tasks

from .queued_tasks import on_queued

PDF = "application/pdf"
NOW = datetime.now(UTC)


@pytest.fixture(autouse=True)
def queued(monkeypatch):
    jobs = []
    on_queued(monkeypatch, file_tasks.process_review_copy, lambda *a: jobs.append(a))
    return jobs


class World:
    pass


@pytest.fixture
async def world(db_session):
    w = World()

    def user(name):
        return User(
            email=f"{name}@example.org",
            hashed_password="x",
            full_name=name.title(),
            is_verified=True,
        )

    w.author, w.eic, w.editor, w.other_editor, w.reviewer = (
        user("author"),
        user("eic"),
        user("editor"),
        user("other"),
        user("reviewer"),
    )
    w.journal = Journal(
        name="Journal of Ecology",
        short_name="eco",
        primary_language="en",
        open_for_submissions=True,
        blind_mode=BlindMode.DOUBLE_BLIND,
        reviewers_per_paper=2,
    )
    db_session.add_all(
        [w.author, w.eic, w.editor, w.other_editor, w.reviewer, w.journal]
    )
    await db_session.flush()
    db_session.add_all(
        [
            JournalMembership(
                user_id=w.eic.id, journal_id=w.journal.id, role=RoleEnum.EDITOR_IN_CHIEF
            ),
            JournalMembership(
                user_id=w.editor.id,
                journal_id=w.journal.id,
                role=RoleEnum.ASSOCIATE_EDITOR,
            ),
            JournalMembership(
                user_id=w.other_editor.id,
                journal_id=w.journal.id,
                role=RoleEnum.ASSOCIATE_EDITOR,
            ),
        ]
    )
    w.m = Manuscript(
        owner_id=w.author.id,
        journal_id=w.journal.id,
        editorial_state="DESK_REVIEW",
        number=1,
        file_path="",
        original_filename="",
    )
    db_session.add(w.m)
    await db_session.flush()
    w.version = ManuscriptVersion(manuscript_id=w.m.id, number=1, submitted_at=NOW)
    db_session.add(w.version)
    await db_session.flush()
    for component in (FileComponent.MANUSCRIPT, FileComponent.BLINDED_MANUSCRIPT):
        db_session.add(
            File(
                manuscript_id=w.m.id,
                version_id=w.version.id,
                stage=FileStage.SUBMISSION,
                component=component,
                storage_key=f"k-{component.value}",
                original_filename=f"{component.value.lower()}.pdf",
                media_type=PDF,
                size_bytes=10,
            )
        )
    db_session.add(
        EditorAssignment(
            manuscript_id=w.m.id, user_id=w.editor.id, is_lead=True, assigned_at=NOW
        )
    )
    await db_session.commit()
    w.current = w.editor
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


async def _state(db_session, w):
    return (
        await db_session.get(Manuscript, w.m.id, populate_existing=True)
    ).editorial_state


async def _events(db_session, prefix):
    rows = await db_session.execute(
        select(DomainEvent.type, DomainEvent.payload)
        .where(DomainEvent.type.like(f"{prefix}%"))
        .order_by(DomainEvent.seq)
    )
    return rows.all()


def _assignment(rnd_id, email, status, user=None):
    return ReviewAssignment(
        round_id=rnd_id,
        invited_email=email,
        invited_name="R",
        status=status,
        user_id=user,
        invited_at=NOW,
    )


# ── Start ─────────────────────────────────────────────────────────────────


async def test_start_freezes_blind_mode_and_asks_for_a_review_copy(
    world, client, db_session, queued
):
    r = await client.post(f"/manuscripts/{world.m.id}/rounds")
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["number"], body["blind_mode"], body["version_number"]) == (
        1,
        "DOUBLE_BLIND",
        1,
    )
    assert body["review_copy_status"] == "PENDING" and body["releasable"] is False
    assert await _state(db_session, world) == "UNDER_REVIEW"

    copy = await db_session.get(File, uuid.UUID(body["review_copy_file_id"]))
    blinded = (
        await db_session.execute(
            select(File).where(File.component == FileComponent.BLINDED_MANUSCRIPT)
        )
    ).scalar_one()
    assert (copy.stage, copy.derived_from_id) == (FileStage.REVIEW_COPY, blinded.id)
    assert len(queued) == 1  # the double-blind processing, after commit

    # Changing the journal's setting later doesn't change the round
    world.journal.blind_mode = BlindMode.SINGLE_BLIND
    await db_session.commit()
    [listed] = (await client.get(f"/manuscripts/{world.m.id}/rounds")).json()
    assert listed["blind_mode"] == "DOUBLE_BLIND"

    assert [t for t, _ in await _events(db_session, "peer_review.round")] == [
        "peer_review.round.started"
    ]
    assert [t for t, _ in await _events(db_session, "editorial_workflow.review")] == [
        "editorial_workflow.review.started"
    ]


async def test_single_blind_uses_the_manuscript_and_is_releasable_at_once(
    world, client, db_session
):
    world.journal.blind_mode = BlindMode.SINGLE_BLIND
    await db_session.commit()
    body = (await client.post(f"/manuscripts/{world.m.id}/rounds")).json()
    assert (body["blind_mode"], body["review_copy_status"], body["releasable"]) == (
        "SINGLE_BLIND",
        AnonStatus.NOT_REQUIRED.value,
        True,
    )


async def test_start_needs_desk_review_and_a_pdf(world, client, db_session):
    world.m.editorial_state = "SUBMITTED"
    await db_session.commit()
    assert (await client.post(f"/manuscripts/{world.m.id}/rounds")).status_code == 409

    world.m.editorial_state = "DESK_REVIEW"
    blinded = (
        await db_session.execute(
            select(File).where(File.component == FileComponent.BLINDED_MANUSCRIPT)
        )
    ).scalar_one()
    await db_session.delete(blinded)
    await db_session.commit()
    r = await client.post(f"/manuscripts/{world.m.id}/rounds")
    assert r.status_code == 422 and r.json()["detail"]["type"].endswith(
        "/no-review-source"
    )


@pytest.mark.parametrize(
    ("who", "code"),
    [("eic", 201), ("other_editor", 404), ("author", 404), ("reviewer", 404)],
)
async def test_who_may_start(world, client, who, code):
    world.current = getattr(world, who)
    assert (await client.post(f"/manuscripts/{world.m.id}/rounds")).status_code == code


async def test_an_editor_who_is_an_author_is_refused(world, client, db_session):
    from app.models.contributor import Contributor

    db_session.add(
        Contributor(
            manuscript_id=world.m.id,
            position=1,
            display_name="E",
            user_id=world.editor.id,
        )
    )
    await db_session.commit()
    assert (await client.post(f"/manuscripts/{world.m.id}/rounds")).status_code == 404


# ── Close and reopen ──────────────────────────────────────────────────────


async def test_close_needs_a_reason_without_reviews(world, client, db_session):
    await client.post(f"/manuscripts/{world.m.id}/rounds")
    r = await client.post(f"/manuscripts/{world.m.id}/rounds/1/close", json={})
    assert r.status_code == 422 and r.json()["detail"]["type"].endswith(
        "/reason-required"
    )
    assert await _state(db_session, world) == "UNDER_REVIEW"

    r = await client.post(
        f"/manuscripts/{world.m.id}/rounds/1/close",
        json={"reason": "No reviewers found"},
    )
    assert r.status_code == 200
    assert r.json()["close_reason"] == "No reviewers found"
    assert await _state(db_session, world) == "AWAITING_DECISION"


async def test_close_cancels_invitations_and_tells_accepted_reviewers(
    world, client, db_session
):
    body = (await client.post(f"/manuscripts/{world.m.id}/rounds")).json()
    rid = uuid.UUID(body["id"])
    other = User(email="writer@example.org", hashed_password="x", full_name="Writer")
    db_session.add(other)
    await db_session.flush()
    db_session.add_all(
        [
            _assignment(rid, "pending@example.org", "INVITED"),
            _assignment(rid, "writer@example.org", "ACCEPTED", other.id),
            _assignment(rid, "rev@example.org", "SUBMITTED", world.reviewer.id),
        ]
    )
    await db_session.commit()

    r = await client.post(f"/manuscripts/{world.m.id}/rounds/1/close", json={})
    assert r.status_code == 200, r.text
    statuses = dict(
        (
            await db_session.execute(
                select(
                    ReviewAssignment.invited_email, ReviewAssignment.status
                ).execution_options(populate_existing=True)
            )
        ).all()
    )
    assert statuses == {
        "pending@example.org": "CANCELLED",
        "writer@example.org": "ACCEPTED",
        "rev@example.org": "SUBMITTED",
    }
    notes = (
        await db_session.execute(
            select(Notification.recipient_email, Notification.body_text).where(
                Notification.type == "peer_review.round_closed"
            )
        )
    ).all()
    assert [e for e, _ in notes] == ["writer@example.org"]
    # Reviewer-facing: no author name and no title
    assert "Author" not in notes[0][1]
    [(_, payload)] = await _events(db_session, "peer_review.round.closed")
    assert payload["reviews"] == 1


async def test_reopen_the_latest_closed_round(world, client, db_session):
    await client.post(f"/manuscripts/{world.m.id}/rounds")
    assert (
        await client.post(f"/manuscripts/{world.m.id}/rounds/1/reopen")
    ).status_code == 409  # still open
    await client.post(
        f"/manuscripts/{world.m.id}/rounds/1/close", json={"reason": "Enough"}
    )
    r = await client.post(f"/manuscripts/{world.m.id}/rounds/1/reopen")
    assert r.status_code == 200
    assert r.json()["closed_at"] is None and r.json()["reopened_at"]
    assert await _state(db_session, world) == "UNDER_REVIEW"
    assert (
        await client.post(f"/manuscripts/{world.m.id}/rounds/9/close", json={})
    ).status_code == 404


# ── "Enough reviews are in" (decision 1: never closes the round) ──────────


async def test_editors_are_told_when_enough_reviews_are_in(world, client, db_session):
    body = (await client.post(f"/manuscripts/{world.m.id}/rounds")).json()
    rnd = await db_session.get(ReviewRound, uuid.UUID(body["id"]))
    db_session.add(_assignment(rnd.id, "a@example.org", "SUBMITTED", world.reviewer.id))
    await db_session.flush()
    assert await rounds.review_submitted(db_session, rnd) is False  # 1 of 2

    db_session.add(_assignment(rnd.id, "b@example.org", "SUBMITTED", world.eic.id))
    await db_session.flush()
    assert await rounds.review_submitted(db_session, rnd) is True
    await db_session.commit()

    notes = (
        await db_session.execute(
            select(Notification.recipient_email, Notification.subject).where(
                Notification.type == "peer_review.enough_reviews"
            )
        )
    ).all()
    assert notes == [("editor@example.org", "ECO-0001: 2 reviews are in")]
    assert await _state(db_session, world) == "UNDER_REVIEW"


async def test_an_editor_who_became_an_author_isnt_told(world, client, db_session):
    body = (await client.post(f"/manuscripts/{world.m.id}/rounds")).json()
    rnd = await db_session.get(ReviewRound, uuid.UUID(body["id"]))
    db_session.add_all(
        [
            _assignment(rnd.id, "a@example.org", "SUBMITTED", world.reviewer.id),
            _assignment(rnd.id, "b@example.org", "SUBMITTED", world.eic.id),
            Contributor(
                manuscript_id=world.m.id,
                position=1,
                display_name="Editor",
                user_id=world.editor.id,
            ),
        ]
    )
    await db_session.flush()
    await rounds.review_submitted(db_session, rnd)
    await db_session.commit()
    assert (await db_session.execute(select(Notification.id))).all() == []


# ── Two editors at once ───────────────────────────────────────────────────


async def test_two_starts_at_once_open_one_round(world, db_session):
    make = async_sessionmaker(db_session.bind, expire_on_commit=False)
    async with make() as first, make() as second:
        # Loaded before the first commits, and held as the request holds it
        seen = await second.get(Manuscript, world.m.id)
        await rounds.start_round(
            first, world.m.id, await first.get(User, world.editor.id)
        )
        with pytest.raises(HTTPException) as refused:
            await rounds.start_round(
                second, world.m.id, await second.get(User, world.editor.id)
            )
    assert refused.value.status_code == 409
    assert seen.number == 1
    assert [r.number for r in await rounds.rounds_of(db_session, world.m.id)] == [1]
