"""
Journal staff API (SPEC-journal-access R3, R4): /journals/{id}/members.

Runs through the real router, service and database (create_all), with
only the current user swapped, so every cell of the permission table is
checked against real queries and constraints.
"""
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.user import User

R = RoleEnum


class World:
    """A journal, a second journal, and helpers to make users with roles."""

    def __init__(self, db):
        self.db = db
        self.current: User | None = None

    async def setup(self):
        self.journal = Journal(name="Here")
        self.other = Journal(name="Elsewhere")
        self.db.add_all([self.journal, self.other])
        await self.db.commit()

    async def user(self, email, *roles, journal=None, platform=False):
        user = User(email=email, hashed_password="x", full_name=email.split("@")[0],
                    affiliation="Uni", is_verified=False)
        self.db.add(user)
        await self.db.flush()
        if platform:
            self.db.add(JournalMembership(user_id=user.id, journal_id=None, role=R.SUPER_ADMIN))
        for role in roles:
            self.db.add(JournalMembership(
                user_id=user.id, journal_id=(journal or self.journal).id, role=role))
        await self.db.commit()
        return user


@pytest.fixture
async def world(db_session):
    w = World(db_session)
    await w.setup()
    return w


@pytest.fixture
async def client(world, db_session):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: world.current
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


def members_url(world, journal=None):
    return f"/journals/{(journal or world.journal).id}/members"


# Caller setups: (journal roles here, is platform admin)
CALLERS = {
    "admin": ((), True),
    "manager": ((R.JOURNAL_MANAGER,), False),
    "eic": ((R.EDITOR_IN_CHIEF,), False),
    "ae": ((R.ASSOCIATE_EDITOR,), False),
    "reviewer": ((R.REVIEWER, R.AUTHOR), False),
    "nobody": ((), False),
}


async def as_caller(world, name):
    roles, platform = CALLERS[name]
    world.current = await world.user(f"{name}-caller@example.org", *roles, platform=platform)
    return world.current


# ── list ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("caller", "status"),
    [("admin", 200), ("manager", 200), ("eic", 200), ("ae", 200),
     ("reviewer", 403), ("nobody", 403)],
)
async def test_who_can_list_staff(world, client, caller, status):
    await as_caller(world, caller)
    assert (await client.get(members_url(world))).status_code == status


async def test_list_shows_staff_of_this_journal_only(world, client):
    await as_caller(world, "admin")
    m = await world.user("m@example.org", R.JOURNAL_MANAGER)
    await world.user("rev@example.org", R.REVIEWER)  # not staff
    await world.user("away@example.org", R.EDITOR_IN_CHIEF, journal=world.other)

    resp = await client.get(members_url(world))
    assert resp.status_code == 200
    [row] = resp.json()
    assert row["role"] == "JOURNAL_MANAGER"
    assert row["user"] == {
        "id": str(m.id), "full_name": "m", "email": "m@example.org", "affiliation": "Uni",
    }
    assert {"id", "created_at"} <= row.keys()


async def test_list_unknown_journal_is_404(world, client):
    await as_caller(world, "admin")
    assert (await client.get(f"/journals/{uuid.uuid4()}/members")).status_code == 404


# ── add: permission table ─────────────────────────────────────────────────

ADD_TABLE = [
    ("admin", R.JOURNAL_MANAGER, 201),
    ("admin", R.EDITOR_IN_CHIEF, 201),
    ("admin", R.ASSOCIATE_EDITOR, 201),
    ("manager", R.JOURNAL_MANAGER, 201),
    ("manager", R.EDITOR_IN_CHIEF, 201),
    ("manager", R.ASSOCIATE_EDITOR, 201),
    ("eic", R.JOURNAL_MANAGER, 403),
    ("eic", R.EDITOR_IN_CHIEF, 403),
    ("eic", R.ASSOCIATE_EDITOR, 201),
    ("ae", R.ASSOCIATE_EDITOR, 403),
    ("reviewer", R.ASSOCIATE_EDITOR, 403),
    ("nobody", R.ASSOCIATE_EDITOR, 403),
]


@pytest.mark.parametrize(("caller", "role", "status"), ADD_TABLE)
async def test_add_staff_permission_table(world, client, db_session, caller, role, status):
    me = await as_caller(world, caller)
    target = await world.user("new@example.org")

    resp = await client.post(members_url(world), json={"email": "new@example.org", "role": role})
    assert resp.status_code == status, resp.text

    rows = (await db_session.execute(
        select(JournalMembership).where(JournalMembership.user_id == target.id)
    )).scalars().all()
    if status == 201:
        assert [(m.journal_id, m.role, m.added_by_id) for m in rows] == [
            (world.journal.id, role, me.id)
        ]
        assert resp.json()["user"]["email"] == "new@example.org"
        assert resp.json()["role"] == role.value
    else:
        assert rows == []


async def test_manager_of_another_journal_cannot_add(world, client):
    world.current = await world.user("m@example.org", R.JOURNAL_MANAGER, journal=world.other)
    await world.user("new@example.org")
    resp = await client.post(
        members_url(world), json={"email": "new@example.org", "role": "ASSOCIATE_EDITOR"}
    )
    assert resp.status_code == 403


# ── add: validation ───────────────────────────────────────────────────────


@pytest.mark.parametrize("role", [R.REVIEWER, R.AUTHOR, R.SUPER_ADMIN, R.PUBLISHER_ADMIN])
async def test_non_staff_role_is_422(world, client, role):
    await as_caller(world, "admin")
    await world.user("new@example.org")
    resp = await client.post(members_url(world), json={"email": "new@example.org", "role": role})
    assert resp.status_code == 422
    assert resp.json()["detail"]["type"] == "https://aksara.science/errors/validation"


async def test_unknown_email_is_422(world, client):
    await as_caller(world, "manager")
    resp = await client.post(
        members_url(world), json={"email": "ghost@example.org", "role": "ASSOCIATE_EDITOR"}
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["type"] == "https://aksara.science/errors/validation"


async def test_email_is_case_insensitive(world, client):
    await as_caller(world, "manager")
    await world.user("new@example.org")
    resp = await client.post(
        members_url(world), json={"email": "New@Example.ORG", "role": "ASSOCIATE_EDITOR"}
    )
    assert resp.status_code == 201


async def test_duplicate_is_409(world, client):
    await as_caller(world, "manager")
    await world.user("new@example.org", R.ASSOCIATE_EDITOR)
    resp = await client.post(
        members_url(world), json={"email": "new@example.org", "role": "ASSOCIATE_EDITOR"}
    )
    assert resp.status_code == 409
    assert resp.json()["detail"]["type"] == "https://aksara.science/errors/conflict"


async def test_second_role_for_same_person_is_allowed(world, client):
    await as_caller(world, "manager")
    await world.user("new@example.org", R.ASSOCIATE_EDITOR)
    resp = await client.post(
        members_url(world), json={"email": "new@example.org", "role": "EDITOR_IN_CHIEF"}
    )
    assert resp.status_code == 201


# ── remove ────────────────────────────────────────────────────────────────


async def _membership(db_session, user, journal, role):
    return (await db_session.execute(
        select(JournalMembership).where(
            JournalMembership.user_id == user.id,
            JournalMembership.journal_id == journal.id,
            JournalMembership.role == role,
        )
    )).scalar_one()


async def _still_there(db_session, membership_id):
    db_session.expire_all()
    return await db_session.get(JournalMembership, membership_id) is not None


REMOVE_TABLE = [
    ("admin", R.JOURNAL_MANAGER, 204),
    ("admin", R.EDITOR_IN_CHIEF, 204),
    ("admin", R.ASSOCIATE_EDITOR, 204),
    ("manager", R.JOURNAL_MANAGER, 204),  # another manager; the caller remains
    ("manager", R.EDITOR_IN_CHIEF, 204),
    ("manager", R.ASSOCIATE_EDITOR, 204),
    ("eic", R.JOURNAL_MANAGER, 403),
    ("eic", R.EDITOR_IN_CHIEF, 403),
    ("eic", R.ASSOCIATE_EDITOR, 204),
    ("ae", R.ASSOCIATE_EDITOR, 403),
    ("reviewer", R.ASSOCIATE_EDITOR, 403),
    ("nobody", R.ASSOCIATE_EDITOR, 403),
]


@pytest.mark.parametrize(("caller", "role", "status"), REMOVE_TABLE)
async def test_remove_staff_permission_table(world, client, db_session, caller, role, status):
    await as_caller(world, caller)
    # A second manager, so removing a manager never hits the last-manager rule here.
    await world.user("keeper@example.org", R.JOURNAL_MANAGER)
    target = await world.user("target@example.org", role)
    m = await _membership(db_session, target, world.journal, role)

    resp = await client.delete(f"{members_url(world)}/{m.id}")
    assert resp.status_code == status, resp.text
    assert await _still_there(db_session, m.id) is (status != 204)


async def test_removing_last_manager_is_409(world, client, db_session):
    me = await as_caller(world, "manager")
    m = await _membership(db_session, me, world.journal, R.JOURNAL_MANAGER)
    resp = await client.delete(f"{members_url(world)}/{m.id}")
    assert resp.status_code == 409
    assert resp.json()["detail"]["type"] == "https://aksara.science/errors/conflict"
    assert await _still_there(db_session, m.id)


async def test_force_from_non_admin_is_ignored(world, client, db_session):
    me = await as_caller(world, "manager")
    m = await _membership(db_session, me, world.journal, R.JOURNAL_MANAGER)
    resp = await client.delete(f"{members_url(world)}/{m.id}?force=true")
    assert resp.status_code == 409
    assert await _still_there(db_session, m.id)


async def test_admin_can_force_remove_last_manager(world, client, db_session):
    await as_caller(world, "admin")
    last = await world.user("last@example.org", R.JOURNAL_MANAGER)
    m = await _membership(db_session, last, world.journal, R.JOURNAL_MANAGER)

    assert (await client.delete(f"{members_url(world)}/{m.id}")).status_code == 409
    assert (await client.delete(f"{members_url(world)}/{m.id}?force=true")).status_code == 204
    assert not await _still_there(db_session, m.id)


async def test_last_manager_rule_counts_this_journal_only(world, client, db_session):
    # A manager of another journal doesn't keep this one managed.
    await as_caller(world, "admin")
    only = await world.user("only@example.org", R.JOURNAL_MANAGER)
    await world.user("away@example.org", R.JOURNAL_MANAGER, journal=world.other)
    m = await _membership(db_session, only, world.journal, R.JOURNAL_MANAGER)
    assert (await client.delete(f"{members_url(world)}/{m.id}")).status_code == 409


async def test_membership_of_another_journal_is_404(world, client, db_session):
    await as_caller(world, "manager")
    away = await world.user("away@example.org", R.ASSOCIATE_EDITOR, journal=world.other)
    m = await _membership(db_session, away, world.other, R.ASSOCIATE_EDITOR)
    assert (await client.delete(f"{members_url(world)}/{m.id}")).status_code == 404
    assert await _still_there(db_session, m.id)


async def test_unknown_membership_is_404(world, client):
    await as_caller(world, "manager")
    assert (await client.delete(f"{members_url(world)}/{uuid.uuid4()}")).status_code == 404


async def test_non_staff_membership_is_404(world, client, db_session):
    # Reviewer/author memberships are managed by their own workflows.
    await as_caller(world, "manager")
    rev = await world.user("rev@example.org", R.REVIEWER)
    m = await _membership(db_session, rev, world.journal, R.REVIEWER)
    assert (await client.delete(f"{members_url(world)}/{m.id}")).status_code == 404
    assert await _still_there(db_session, m.id)


# ── events (SPEC-events R7, task E6) ──────────────────────────────────────

from app.models import ActorType, DomainEvent  # noqa: E402


async def _events(db_session):
    rows = await db_session.execute(
        select(DomainEvent)
        .order_by(DomainEvent.seq)
        .execution_options(populate_existing=True)
    )
    return rows.scalars().all()


def _summary(ev):
    return (ev.type, ev.journal_id, ev.actor_type, ev.actor_id, ev.payload)


async def test_add_emits_one_event(world, client, db_session):
    me = await as_caller(world, "manager")
    target = await world.user("new@example.org")
    resp = await client.post(
        members_url(world), json={"email": "new@example.org", "role": "ASSOCIATE_EDITOR"}
    )
    assert resp.status_code == 201

    [ev] = await _events(db_session)
    assert _summary(ev) == (
        "journal_access.membership.added",
        world.journal.id,
        ActorType.USER,
        me.id,
        {
            "membership_id": resp.json()["id"],
            "user_id": str(target.id),
            "role": "ASSOCIATE_EDITOR",
        },
    )


async def test_remove_emits_one_event(world, client, db_session):
    me = await as_caller(world, "manager")
    target = await world.user("target@example.org", R.EDITOR_IN_CHIEF)
    m = await _membership(db_session, target, world.journal, R.EDITOR_IN_CHIEF)
    assert (await client.delete(f"{members_url(world)}/{m.id}")).status_code == 204

    [ev] = await _events(db_session)
    assert _summary(ev) == (
        "journal_access.membership.removed",
        world.journal.id,
        ActorType.USER,
        me.id,
        {"membership_id": str(m.id), "user_id": str(target.id), "role": "EDITOR_IN_CHIEF"},
    )


async def test_force_remove_of_last_manager_emits_force_removed(world, client, db_session):
    admin = await as_caller(world, "admin")
    last = await world.user("last@example.org", R.JOURNAL_MANAGER)
    m = await _membership(db_session, last, world.journal, R.JOURNAL_MANAGER)
    assert (await client.delete(f"{members_url(world)}/{m.id}?force=true")).status_code == 204

    [ev] = await _events(db_session)
    assert _summary(ev) == (
        "journal_access.membership.force_removed",
        world.journal.id,
        ActorType.USER,
        admin.id,
        {"membership_id": str(m.id), "user_id": str(last.id), "role": "JOURNAL_MANAGER"},
    )


async def test_force_flag_without_need_is_a_plain_removal(world, client, db_session):
    await as_caller(world, "admin")
    await world.user("keeper@example.org", R.JOURNAL_MANAGER)
    other = await world.user("other@example.org", R.JOURNAL_MANAGER)
    m = await _membership(db_session, other, world.journal, R.JOURNAL_MANAGER)
    assert (await client.delete(f"{members_url(world)}/{m.id}?force=true")).status_code == 204
    assert [e.type for e in await _events(db_session)] == ["journal_access.membership.removed"]


async def test_refused_changes_emit_nothing(world, client, db_session):
    me = await as_caller(world, "manager")
    mine = await _membership(db_session, me, world.journal, R.JOURNAL_MANAGER)
    await world.user("dup@example.org", R.ASSOCIATE_EDITOR)
    await world.user("new@example.org")

    # Last manager, duplicate, unknown user, non-staff role
    assert (await client.delete(f"{members_url(world)}/{mine.id}")).status_code == 409
    for body, code in [
        ({"email": "dup@example.org", "role": "ASSOCIATE_EDITOR"}, 409),
        ({"email": "ghost@example.org", "role": "ASSOCIATE_EDITOR"}, 422),
        ({"email": "new@example.org", "role": "REVIEWER"}, 422),
    ]:
        assert (await client.post(members_url(world), json=body)).status_code == code

    # No permission
    world.current = await world.user("eic@example.org", R.EDITOR_IN_CHIEF)
    resp = await client.post(
        members_url(world), json={"email": "new@example.org", "role": "JOURNAL_MANAGER"}
    )
    assert resp.status_code == 403
    assert (await client.delete(f"{members_url(world)}/{mine.id}")).status_code == 403

    assert await _events(db_session) == []
