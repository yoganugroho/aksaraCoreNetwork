"""
Timeline and queue (SPEC-editorial-workflow R5, task W4; success criteria 3
and 6). Real database (create_all), over HTTP.
"""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.editorial_workflow import events as ew
from app.events import Actor, emit
from app.main import create_app
from app.models.contributor import Contributor
from app.models.editor_assignment import EditorAssignment
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import EditorialState as State
from app.models.manuscript import Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.user import User


class World:
    pass


@pytest.fixture
async def world(db_session):
    w = World()
    names = [
        "author",
        "coauthor",
        "eic",
        "ae1",
        "ae2",
        "eic_author",
        "reviewer",
        "outsider",
    ]
    for n in names:
        setattr(
            w,
            n,
            User(email=f"{n}@example.org", hashed_password="x", full_name=n.title()),
        )
    w.journal = Journal(
        name="Journal of Ecology", short_name="eco", primary_language="en"
    )
    db_session.add_all([*(getattr(w, n) for n in names), w.journal])
    await db_session.flush()
    for u, role in [
        (w.eic, RoleEnum.EDITOR_IN_CHIEF),
        (w.ae1, RoleEnum.ASSOCIATE_EDITOR),
        (w.ae2, RoleEnum.ASSOCIATE_EDITOR),
        (w.eic_author, RoleEnum.EDITOR_IN_CHIEF),
    ]:
        db_session.add(
            JournalMembership(user_id=u.id, journal_id=w.journal.id, role=role)
        )

    start = datetime.now(UTC) - timedelta(days=30)
    w.ms = {}

    async def manuscript(key, state, lead=None, owner=None):
        n = len(w.ms) + 1
        m = Manuscript(
            owner_id=(owner or w.author).id,
            journal_id=w.journal.id,
            editorial_state=state.value,
            number=None if state == State.DRAFT else n,
            file_path="x",
            original_filename="x.pdf",
            updated_at=start + timedelta(days=n),
        )
        db_session.add(m)
        await db_session.flush()
        db_session.add(
            ManuscriptVersion(
                manuscript_id=m.id,
                number=1,
                submitted_at=None if state == State.DRAFT else start,
            )
        )
        if lead is not None:
            db_session.add(
                EditorAssignment(manuscript_id=m.id, user_id=lead.id, is_lead=True)
            )
        w.ms[key] = m
        return m

    await manuscript("new", State.SUBMITTED)
    await manuscript("desk", State.DESK_REVIEW, w.ae1)
    await manuscript("review", State.UNDER_REVIEW, w.ae2)
    await manuscript("await", State.AWAITING_DECISION, w.ae1)
    await manuscript("returned", State.RETURNED_TO_AUTHOR, w.ae1)
    await manuscript("revision", State.REVISION_REQUESTED, w.ae2)
    await manuscript("draft", State.DRAFT)
    await manuscript("rejected", State.DESK_REJECTED, w.ae1)
    await manuscript("own", State.SUBMITTED, owner=w.eic_author)

    # The coauthor and the EIC-author are linked contributors of "desk".
    m = w.ms["desk"]
    for i, u in enumerate((w.coauthor, w.eic_author), start=1):
        db_session.add(
            Contributor(
                manuscript_id=m.id, position=i, display_name=u.full_name, user_id=u.id
            )
        )
    j = w.journal.id
    emit(
        db_session,
        ew.EDITOR_ASSIGNED,
        actor=Actor.user(w.eic.id),
        journal_id=j,
        manuscript_id=m.id,
        payload={"editor_id": w.ae1.id, "is_lead": True},
    )
    emit(
        db_session,
        ew.DESK_REVIEW_STARTED,
        actor=Actor.user(w.eic.id),
        journal_id=j,
        manuscript_id=m.id,
    )
    # An author-visible event acted by someone who is neither staff nor author.
    emit(
        db_session,
        ew.REVIEW_STARTED,
        actor=Actor.user(w.reviewer.id),
        journal_id=j,
        manuscript_id=m.id,
    )
    await db_session.commit()
    w.current = w.eic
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


# ── Timeline (criterion 6) ──────────────────────────────────────────────────


async def _timeline(client, world, who):
    world.current = getattr(world, who)
    return await client.get(f"/manuscripts/{world.ms['desk'].id}/timeline")


async def test_staff_see_every_event(client, world):
    for who in ("eic", "ae1"):
        r = await _timeline(client, world, who)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["view"] == "STAFF"
        assert [i["type"] for i in body["items"]] == [
            ew.EDITOR_ASSIGNED,
            ew.DESK_REVIEW_STARTED,
            ew.REVIEW_STARTED,
        ]
        assert body["items"][2]["actor"]["name"] == "Reviewer"


@pytest.mark.parametrize("who", ["author", "coauthor", "eic_author"])
async def test_authors_get_the_author_view_without_reviewer_identity(
    client, world, who
):
    r = await _timeline(client, world, who)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["view"] == "AUTHOR"
    assert [(i["type"], i["actor_name"]) for i in body["items"]] == [
        (ew.DESK_REVIEW_STARTED, "Eic"),
        (ew.REVIEW_STARTED, None),
    ]
    assert "reviewer" not in r.text.lower().replace(ew.REVIEW_STARTED, "")


@pytest.mark.parametrize("who", ["ae2", "outsider", "reviewer"])
async def test_no_timeline_for_who_cant_see_the_manuscript(client, world, who):
    assert (await _timeline(client, world, who)).status_code == 404


# ── Queue (R5; criterion 3) ─────────────────────────────────────────────────


async def _queue(client, world, who, **params):
    world.current = getattr(world, who)
    r = await client.get(f"/journals/{world.journal.id}/queue", params=params)
    assert r.status_code == 200, r.text
    ids = {str(m.id): k for k, m in world.ms.items()}
    return {group: [ids[row["id"]] for row in rows] for group, rows in r.json().items()}


async def test_an_eic_sees_every_group(client, world):
    assert await _queue(client, world, "eic") == {
        "needs_editor": ["new", "own"],
        "desk_review": ["desk"],
        "under_review": ["review"],
        "awaiting_decision": ["await"],
        "with_author": ["returned", "revision"],
    }


async def test_an_eic_who_is_an_author_doesnt_see_their_papers(client, world):
    q = await _queue(client, world, "eic_author")
    assert q["needs_editor"] == ["new"]
    assert q["desk_review"] == []  # a linked contributor of "desk"


async def test_the_lead_editor_is_shown(client, world):
    world.current = world.eic
    r = await client.get(f"/journals/{world.journal.id}/queue")
    [row] = r.json()["desk_review"]
    assert (row["lead_editor_id"], row["lead_editor_name"]) == (
        str(world.ae1.id),
        "Ae1",
    )
    assert r.json()["needs_editor"][0]["lead_editor_id"] is None


async def test_filter_by_editor(client, world):
    q = await _queue(client, world, "eic", editor_id=str(world.ae2.id))
    assert q == {
        "needs_editor": [],
        "desk_review": [],
        "under_review": ["review"],
        "awaiting_decision": [],
        "with_author": ["revision"],
    }
    assert (
        sum(map(len, (await _queue(client, world, "eic", mine="true")).values())) == 0
    )


async def test_associate_editors_see_only_their_own_by_default(client, world):
    mine = {
        "needs_editor": [],
        "desk_review": ["desk"],
        "under_review": [],
        "awaiting_decision": ["await"],
        "with_author": ["returned"],
    }
    assert await _queue(client, world, "ae1") == mine
    # Not "mine" still can't reach past R2 visibility.
    assert await _queue(client, world, "ae1", mine="false") == mine


async def test_the_queue_is_staff_only(client, world):
    for who in ("author", "outsider"):
        world.current = getattr(world, who)
        r = await client.get(f"/journals/{world.journal.id}/queue")
        assert r.status_code == 403
