"""
The decision page and recommendations (SPEC-decisions R1, R2; task D2;
criterion 1): what the handling editor and EIC see, who may recommend, and
that a staff member who is an author gets neither. Real database
(create_all); the review rows are written directly.
"""

from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models import Decision, Notification
from app.models.contributor import Contributor
from app.models.editor_assignment import EditorAssignment
from app.models.file import File, FileComponent, FileStage
from app.models.journal import BlindMode, Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.review import Review
from app.models.review_assignment import ReviewAssignment
from app.models.review_round import ReviewerAlias, ReviewRound
from app.models.user import User
from app.notifications.types import NotificationType

NOW = datetime.now(UTC)


class World:
    pass


def _user(name):
    return User(
        email=f"{name}@example.org",
        hashed_password="x",
        full_name=name.title(),
        is_verified=True,
    )


@pytest.fixture
async def world(db_session):
    w = World()
    w.author, w.editor, w.eic, w.staff_author, w.unassigned, w.manager = (
        _user(n)
        for n in ("author", "editor", "eic", "staffauthor", "unassigned", "manager")
    )
    w.r1, w.r2, w.r3 = (_user(n) for n in ("grace", "alan", "barbara"))
    w.journal = Journal(
        name="Journal of Ecology",
        short_name="eco",
        primary_language="en",
        open_for_submissions=True,
        blind_mode=BlindMode.DOUBLE_BLIND,
    )
    db_session.add_all(
        [w.author, w.editor, w.eic, w.staff_author, w.unassigned, w.manager]
        + [w.r1, w.r2, w.r3]
    )
    db_session.add(w.journal)
    await db_session.flush()
    for user, role in (
        (w.editor, RoleEnum.ASSOCIATE_EDITOR),
        (w.unassigned, RoleEnum.ASSOCIATE_EDITOR),
        (w.manager, RoleEnum.JOURNAL_MANAGER),
        (w.eic, RoleEnum.EDITOR_IN_CHIEF),
        (w.staff_author, RoleEnum.EDITOR_IN_CHIEF),
    ):
        db_session.add(
            JournalMembership(user_id=user.id, journal_id=w.journal.id, role=role)
        )
    w.m = Manuscript(
        owner_id=w.author.id,
        journal_id=w.journal.id,
        editorial_state="AWAITING_DECISION",
        number=7,
        file_path="",
        original_filename="",
    )
    db_session.add(w.m)
    await db_session.flush()
    w.v1 = ManuscriptVersion(
        manuscript_id=w.m.id,
        number=1,
        submitted_at=NOW,
        snapshot={"texts": [], "contributors": []},
    )
    w.v2 = ManuscriptVersion(
        manuscript_id=w.m.id,
        number=2,
        submitted_at=NOW,
        snapshot={
            "texts": [],
            "contributors": [],
            "response_to_reviewers": "We added controls.",
        },
    )
    db_session.add_all([w.v1, w.v2])
    await db_session.flush()
    db_session.add_all(
        [
            Contributor(
                manuscript_id=w.m.id,
                position=1,
                display_name="Staff Author",
                email="staffauthor@example.org",
                user_id=w.staff_author.id,
            ),
            EditorAssignment(
                manuscript_id=w.m.id, user_id=w.editor.id, is_lead=True, assigned_at=NOW
            ),
            File(
                manuscript_id=w.m.id,
                version_id=w.v2.id,
                stage=FileStage.SUBMISSION,
                component=FileComponent.RESPONSE_TO_REVIEWERS,
                storage_key="resp",
                original_filename="response.pdf",
                media_type="application/pdf",
                size_bytes=10,
            ),
        ]
    )
    for n, user in ((1, w.r1), (2, w.r2), (3, w.r3)):
        db_session.add(ReviewerAlias(manuscript_id=w.m.id, user_id=user.id, number=n))
    rounds = []
    for n, version in ((1, w.v1), (2, w.v2)):
        rnd = ReviewRound(
            manuscript_id=w.m.id,
            version_id=version.id,
            number=n,
            blind_mode="DOUBLE_BLIND",
            started_at=NOW,
            closed_at=NOW,
        )
        db_session.add(rnd)
        rounds.append(rnd)
    await db_session.flush()

    async def review(rnd, user, recommendation, submitted=True, **kw):
        a = ReviewAssignment(
            round_id=rnd.id,
            invited_email=user.email,
            invited_name=user.full_name,
            user_id=user.id,
            status="SUBMITTED" if submitted else "ACCEPTED",
            invited_at=NOW,
        )
        db_session.add(a)
        await db_session.flush()
        r = Review(
            assignment_id=a.id,
            recommendation=recommendation,
            submitted_at=NOW if submitted else None,
            **kw,
        )
        db_session.add(r)
        await db_session.flush()
        return r

    w.rev1 = await review(
        rounds[0],
        w.r1,
        "MAJOR_REVISION",
        comments_to_author="Add controls.",
        confidential_comments="Overclaimed.",
        answers={"clarity": 3},
        assistant_used=True,
    )
    w.rev2 = await review(rounds[0], w.r2, "MAJOR_REVISION")
    # a draft: not shown
    w.unsubmitted = await review(rounds[0], w.r3, "ACCEPT", submitted=False)
    w.rev3 = await review(
        rounds[1],
        w.r1,
        "MINOR_REVISION",
        comments_to_author="Nearly there.",
        confidential_comments="Secret thing.",
    )
    w.rounds = rounds
    db_session.add(
        File(
            manuscript_id=w.m.id,
            version_id=w.v1.id,
            stage=FileStage.REVIEW_ATTACHMENT,
            storage_key="att",
            original_filename="notes.pdf",
            media_type="application/pdf",
            size_bytes=10,
            uploaded_by=w.r1.id,
        )
    )
    w.earlier = Decision(
        manuscript_id=w.m.id,
        version_id=w.v1.id,
        round_id=rounds[0].id,
        kind="DECISION",
        type="MAJOR_REVISION",
        status="SENT",
        letter_text="Dear Author, please revise.",
        included_review_ids=[str(w.rev1.id), str(w.rev2.id)],
        created_by=w.eic.id,
        sent_by=w.eic.id,
        sent_at=NOW,
    )
    db_session.add(w.earlier)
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


def _url(world, tail="decision-context"):
    return f"/manuscripts/{world.m.id}/{tail}"


# ── The decision page (R2) ────────────────────────────────────────────────


@pytest.mark.parametrize("who", ["editor", "eic"])
async def test_the_context_has_everything_the_decision_needs(world, client, who):
    world.current = getattr(world, who)
    r = await client.get(_url(world))
    assert r.status_code == 200, r.text
    body = r.json()

    reviews = body["reviews"]
    assert [(x["round_number"], x["alias"]) for x in reviews] == [
        (1, "Reviewer 1"),
        (1, "Reviewer 2"),
        (2, "Reviewer 1"),
    ]
    first = reviews[0]
    assert first["review_id"] == str(world.rev1.id)
    assert (first["reviewer_name"], first["reviewer_email"]) == (
        "Grace",
        "grace@example.org",
    )
    assert (first["comments_to_author"], first["confidential_comments"]) == (
        "Add controls.",
        "Overclaimed.",
    )
    assert (first["answers"], first["assistant_used"]) == ({"clarity": 3}, True)
    assert [f["original_filename"] for f in first["attachments"]] == ["notes.pdf"]

    assert body["recommendation_counts"] == [
        {"round_number": 1, "counts": {"MAJOR_REVISION": 2}},
        {"round_number": 2, "counts": {"MINOR_REVISION": 1}},
    ]
    [earlier] = body["decisions"]
    assert (earlier["id"], earlier["type"], earlier["letter_text"]) == (
        str(world.earlier.id),
        "MAJOR_REVISION",
        "Dear Author, please revise.",
    )
    assert earlier["included_review_ids"] == [str(world.rev1.id), str(world.rev2.id)]
    assert body["recommendations"] == []

    v1, v2 = body["versions"]
    assert (v1["number"], v1["response_to_reviewers"], v1["response_files"]) == (
        1,
        None,
        [],
    )
    assert (v2["number"], v2["response_to_reviewers"]) == (2, "We added controls.")
    assert [f["original_filename"] for f in v2["response_files"]] == ["response.pdf"]


async def test_other_staff_get_403_and_authors_404(world, client):
    world.current = world.manager
    assert (await client.get(_url(world))).status_code == 403
    world.current = world.unassigned  # an associate editor not on it
    assert (await client.get(_url(world))).status_code == 404
    for who in ("author", "staff_author", "r1"):
        world.current = getattr(world, who)
        assert (await client.get(_url(world))).status_code == 404, who


# ── Recommendations (R1, criterion 1) ─────────────────────────────────────


async def test_a_handling_editor_recommends_and_the_eic_is_told(
    world, client, db_session
):
    r = await client.post(
        _url(world, "recommendations"),
        json={"type": "ACCEPT", "note": "Both reviewers are now satisfied."},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["type"], body["note"], body["recommended_by"]) == (
        "ACCEPT",
        "Both reviewers are now satisfied.",
        "Editor",
    )

    row = await db_session.get(Decision, body["id"])
    assert (row.kind, row.status, row.version_id, row.sent_by) == (
        "RECOMMENDATION",
        "SENT",
        world.v2.id,
        world.editor.id,
    )
    told = (
        (
            await db_session.execute(
                select(Notification.user_id).where(
                    Notification.type == NotificationType.DECISIONS_RECOMMENDATION.value
                )
            )
        )
        .scalars()
        .all()
    )
    # The EIC who is an author of the manuscript is not told (path 9)
    assert told == [world.eic.id]

    world.current = world.eic
    [seen] = (await client.get(_url(world))).json()["recommendations"]
    assert (seen["type"], seen["note"], seen["recommended_by"]) == (
        "ACCEPT",
        "Both reviewers are now satisfied.",
        "Editor",
    )


async def test_only_the_handling_editor_recommends(world, client):
    body = {"type": "REJECT", "note": "Weak."}
    world.current = world.eic
    assert (
        await client.post(_url(world, "recommendations"), json=body)
    ).status_code == 403
    for who in ("unassigned", "staff_author", "author"):
        world.current = getattr(world, who)
        r = await client.post(_url(world, "recommendations"), json=body)
        assert r.status_code == 404, who


async def test_recommendation_checks(world, client, db_session):
    for body in (
        {"type": "TRANSFER", "note": "x"},
        {"type": "ACCEPT", "note": ""},
        {"type": "ACCEPT"},
    ):
        r = await client.post(_url(world, "recommendations"), json=body)
        assert r.status_code == 422, body

    world.m.editorial_state = "UNDER_REVIEW"
    await db_session.commit()
    r = await client.post(
        _url(world, "recommendations"), json={"type": "ACCEPT", "note": "Fine."}
    )
    assert r.status_code == 409
