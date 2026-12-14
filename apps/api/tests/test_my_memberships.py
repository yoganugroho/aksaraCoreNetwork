"""
Where does the current user hold roles? (SPEC-journal-access R4)
GET /journals/mine and the memberships field on GET /auth/me, through the
real routers and database.
"""
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.user import User

R = RoleEnum


@pytest.fixture
async def setup(db_session):
    me = User(email="me@example.org", hashed_password="x", full_name="Me", is_verified=False)
    someone = User(email="s@example.org", hashed_password="x", full_name="S", is_verified=False)
    alpha, beta, gamma = Journal(name="Alpha"), Journal(name="Beta"), Journal(name="Gamma")
    db_session.add_all([me, someone, alpha, beta, gamma])
    await db_session.flush()
    db_session.add_all(
        [
            JournalMembership(user_id=me.id, journal_id=None, role=R.SUPER_ADMIN),
            JournalMembership(user_id=me.id, journal_id=alpha.id, role=R.JOURNAL_MANAGER),
            JournalMembership(user_id=me.id, journal_id=alpha.id, role=R.EDITOR_IN_CHIEF),
            JournalMembership(user_id=me.id, journal_id=beta.id, role=R.REVIEWER),
            # Someone else's role must not leak into mine.
            JournalMembership(user_id=someone.id, journal_id=gamma.id, role=R.AUTHOR),
        ]
    )
    await db_session.commit()
    return SimpleWorld(me, someone, alpha, beta, gamma)


class SimpleWorld:
    def __init__(self, me, someone, alpha, beta, gamma):
        self.me, self.someone = me, someone
        self.alpha, self.beta, self.gamma = alpha, beta, gamma
        self.current = me


@pytest.fixture
async def client(setup, db_session):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: setup.current
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


async def test_journals_mine_lists_journals_where_i_hold_roles(setup, client):
    resp = await client.get("/journals/mine")
    assert resp.status_code == 200, resp.text
    got = {row["journal"]["name"]: row["roles"] for row in resp.json()}
    assert got == {
        "Alpha": ["EDITOR_IN_CHIEF", "JOURNAL_MANAGER"],
        "Beta": ["REVIEWER"],
    }
    alpha = next(r for r in resp.json() if r["journal"]["name"] == "Alpha")
    assert alpha["journal"]["id"] == str(setup.alpha.id)


async def test_journals_mine_hides_review_guidelines_from_authors(setup, client, db_session):
    """An author sees the journal they submitted to, not its AI review guidelines."""
    setup.gamma.review_guidelines = "Be strict with methods."
    await db_session.commit()
    setup.current = setup.someone
    (row,) = (await client.get("/journals/mine")).json()
    assert (row["journal"]["name"], row["journal"]["review_guidelines"]) == ("Gamma", None)


async def test_journals_mine_is_empty_without_journal_roles(setup, client, db_session):
    setup.current = User(
        email="new@example.org", hashed_password="x", full_name="N", is_verified=False
    )
    db_session.add(setup.current)
    await db_session.commit()
    resp = await client.get("/journals/mine")
    assert resp.status_code == 200
    assert resp.json() == []


async def test_journals_mine_is_not_parsed_as_a_journal_id(client):
    # /journals/{journal_id} is declared too; "mine" must not hit it (422).
    assert (await client.get("/journals/mine")).status_code == 200


async def test_auth_me_lists_memberships_and_platform_roles(setup, client):
    resp = await client.get("/auth/me")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["roles"] == ["SUPER_ADMIN"]  # platform roles only
    got = sorted((m["journal_name"], m["role"]) for m in body["memberships"])
    assert got == [
        ("Alpha", "EDITOR_IN_CHIEF"),
        ("Alpha", "JOURNAL_MANAGER"),
        ("Beta", "REVIEWER"),
    ]
    alpha_ids = {m["journal_id"] for m in body["memberships"] if m["journal_name"] == "Alpha"}
    assert alpha_ids == {str(setup.alpha.id)}
    # The sidebar links each journal's public page by short name.
    alpha_short = {m["journal_short_name"] for m in body["memberships"] if m["journal_name"] == "Alpha"}
    assert alpha_short == {setup.alpha.short_name}
