"""
Handling editors and who sees what (SPEC-editorial-workflow R2, task W2;
success criteria 2 and 3). Real database (create_all), over HTTP.
"""

from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.files.access import ViewerRole, viewer_role
from app.main import create_app
from app.models import DomainEvent, Notification
from app.models.contributor import Contributor
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import EditorialState, Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.user import User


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

    names = [
        "submitter",
        "eic",
        "manager",
        "ae1",
        "ae2",
        "author_ae",
        "reviewer",
        "outsider",
    ]
    for n in names:
        setattr(w, n, user(n))
    w.journal = Journal(
        name="Journal of Ecology", short_name="eco", primary_language="en"
    )
    db_session.add_all([*(getattr(w, n) for n in names), w.journal])
    await db_session.flush()

    for u, role in [
        (w.eic, RoleEnum.EDITOR_IN_CHIEF),
        (w.manager, RoleEnum.JOURNAL_MANAGER),
        (w.ae1, RoleEnum.ASSOCIATE_EDITOR),
        (w.ae2, RoleEnum.ASSOCIATE_EDITOR),
        (w.author_ae, RoleEnum.ASSOCIATE_EDITOR),
        (w.reviewer, RoleEnum.REVIEWER),
        (w.submitter, RoleEnum.AUTHOR),
        # The submitter is also an editor of this journal (path 9).
        (w.submitter, RoleEnum.ASSOCIATE_EDITOR),
    ]:
        db_session.add(
            JournalMembership(user_id=u.id, journal_id=w.journal.id, role=role)
        )

    w.m = Manuscript(
        owner_id=w.submitter.id,
        journal_id=w.journal.id,
        editorial_state=EditorialState.SUBMITTED.value,
        number=1,
        file_path="x",
        original_filename="x.pdf",
    )
    db_session.add(w.m)
    await db_session.flush()
    db_session.add_all(
        [
            ManuscriptVersion(
                manuscript_id=w.m.id, number=1, submitted_at=datetime.now(UTC)
            ),
            Contributor(
                manuscript_id=w.m.id,
                position=1,
                display_name="Author Ae",
                user_id=w.author_ae.id,
            ),
        ]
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


def _editors(w):
    return f"/manuscripts/{w.m.id}/editors"


async def _assign(client, w, user):
    return await client.post(_editors(w), json={"user_id": str(user.id)})


async def _events(db, type_):
    found = await db.execute(select(DomainEvent).where(DomainEvent.type == type_))
    return list(found.scalars())


async def _state(db, w):
    await db.refresh(w.m)
    return w.m.editorial_state


# ── Assigning ───────────────────────────────────────────────────────────────


async def test_first_assignment_is_lead_and_starts_desk_review(
    client, world, db_session
):
    r = await _assign(client, world, world.ae1)
    assert r.status_code == 201, r.text
    [editor] = r.json()
    assert editor["user_id"] == str(world.ae1.id)
    assert editor["is_lead"] is True
    assert await _state(db_session, world) == EditorialState.DESK_REVIEW.value

    [started] = await _events(db_session, "editorial_workflow.desk_review.started")
    assert started.actor_id == world.eic.id
    [assigned] = await _events(db_session, "editorial_workflow.editor.assigned")
    assert assigned.payload["editor_id"] == str(world.ae1.id)
    assert assigned.payload["is_lead"] is True

    notes = await db_session.execute(
        select(Notification.type, Notification.recipient_email)
    )
    assert notes.all() == [("editorial_workflow.editor_assigned", "ae1@example.org")]


async def test_a_manager_may_assign_and_an_eic_may_assign_themselves(
    client, world, db_session
):
    world.current = world.manager
    assert (await _assign(client, world, world.eic)).status_code == 201
    assert await _state(db_session, world) == EditorialState.DESK_REVIEW.value

    world.current = world.eic
    r = await _assign(client, world, world.ae1)
    assert r.status_code == 201
    assert [e["is_lead"] for e in r.json()] == [True, False]
    assert len(await _events(db_session, "editorial_workflow.desk_review.started")) == 1


async def test_more_editors_lead_change_and_removal(client, world, db_session):
    await _assign(client, world, world.ae1)
    await _assign(client, world, world.ae2)
    assert (await _assign(client, world, world.ae2)).status_code == 409

    r = await client.post(f"{_editors(world)}/{world.ae2.id}/lead")
    assert r.status_code == 200, r.text
    leads = {e["user_id"]: e["is_lead"] for e in r.json()}
    assert leads == {str(world.ae1.id): False, str(world.ae2.id): True}
    [changed] = await _events(db_session, "editorial_workflow.editor.lead_changed")
    assert changed.payload == {"editor_id": str(world.ae2.id)}

    # Removing the lead hands the lead to the editor who stays.
    r = await client.delete(f"{_editors(world)}/{world.ae2.id}")
    assert r.status_code == 200, r.text
    assert [(e["user_id"], e["is_lead"]) for e in r.json()] == [
        (str(world.ae1.id), True)
    ]
    [removed] = await _events(db_session, "editorial_workflow.editor.removed")
    assert removed.payload == {"editor_id": str(world.ae2.id)}

    # The last editor stays.
    r = await client.delete(f"{_editors(world)}/{world.ae1.id}")
    assert r.status_code == 409
    assert r.json()["detail"]["type"].endswith("/last-editor")

    r = await client.get(_editors(world))
    assert [e["user_id"] for e in r.json()] == [str(world.ae1.id)]


async def test_an_author_cant_be_assigned_and_isnt_named(client, world, db_session):
    for author in (world.submitter, world.author_ae):
        r = await _assign(client, world, author)
        assert r.status_code == 422, r.text
        body = r.text
        assert r.json()["detail"]["type"].endswith("/editor-is-an-author")
        for other in (world.submitter, world.author_ae):
            assert other.email not in body
            assert other.full_name not in body
    assert await _state(db_session, world) == EditorialState.SUBMITTED.value
    assert await _events(db_session, "editorial_workflow.editor.assigned") == []


@pytest.mark.parametrize("who", ["manager", "reviewer", "outsider"])
async def test_only_editors_of_the_journal_can_be_assigned(client, world, who):
    r = await _assign(client, world, getattr(world, who))
    assert r.status_code == 422
    assert r.json()["detail"]["type"].endswith("/not-an-editor")


async def test_only_an_eic_or_manager_manages_editors(client, world):
    await _assign(client, world, world.ae1)

    world.current = world.ae1  # assigned: sees it, may not manage
    assert (await client.get(_editors(world))).status_code == 200
    assert (await _assign(client, world, world.ae2)).status_code == 403

    for who in (world.ae2, world.outsider, world.reviewer):
        world.current = who
        assert (await client.get(_editors(world))).status_code == 404
        assert (await _assign(client, world, world.ae2)).status_code == 404


async def test_a_manager_who_is_the_author_cant_manage_editors(
    client, world, db_session
):
    db_session.add(
        JournalMembership(
            user_id=world.author_ae.id,
            journal_id=world.journal.id,
            role=RoleEnum.JOURNAL_MANAGER,
        )
    )
    await db_session.commit()
    world.current = world.author_ae
    assert (await _assign(client, world, world.ae1)).status_code == 404


async def test_no_editors_on_a_draft_or_a_final_state(client, world, db_session):
    for state in (EditorialState.DRAFT, EditorialState.WITHDRAWN):
        world.m.editorial_state = state.value
        await db_session.commit()
        r = await _assign(client, world, world.ae1)
        assert r.status_code in (404, 409), state


# ── Who sees what (decision 2) ──────────────────────────────────────────────


async def _listed(client, world):
    r = await client.get(f"/journals/{world.journal.id}/submissions")
    assert r.status_code == 200, r.text
    return [i["id"] for i in r.json()["items"]]


async def test_an_associate_editor_sees_only_assigned_manuscripts(
    client, world, db_session
):
    detail = f"/journals/{world.journal.id}/submissions/{world.m.id}"

    world.current = world.ae1
    assert await _listed(client, world) == []
    assert (await client.get(detail)).status_code == 404
    assert await viewer_role(db_session, world.ae1, world.m) is None

    world.current = world.eic
    assert await _listed(client, world) == [str(world.m.id)]
    assert await viewer_role(db_session, world.eic, world.m) == ViewerRole.STAFF
    await _assign(client, world, world.ae1)

    world.current = world.ae1
    assert await _listed(client, world) == [str(world.m.id)]
    assert (await client.get(detail)).status_code == 200
    assert await viewer_role(db_session, world.ae1, world.m) == ViewerRole.STAFF

    # Removed again: hidden again.
    world.current = world.eic
    await _assign(client, world, world.ae2)
    await client.delete(f"{_editors(world)}/{world.ae1.id}")
    world.current = world.ae1
    assert await _listed(client, world) == []
    assert await viewer_role(db_session, world.ae1, world.m) is None


async def test_assignment_makes_the_editor_a_handling_editor(client, world, db_session):
    from app.editorial_workflow.state import is_handling_editor

    assert not await is_handling_editor(db_session, world.m, world.ae1.id)
    await _assign(client, world, world.ae1)
    assert await is_handling_editor(db_session, world.m, world.ae1.id)
    assert not await is_handling_editor(db_session, world.m, world.ae2.id)
