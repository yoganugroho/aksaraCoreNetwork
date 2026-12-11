"""
Per-journal permission checks (SPEC-journal-access R2, R3).

Unit tests use a fake session; the last group runs the real queries
against the create_all test database.
"""
import uuid
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core import permissions
from app.core.database import get_db
from app.core.dependencies import (
    JournalAccess,
    get_current_user,
    get_journal_roles,
    get_platform_roles,
    require_journal_role,
    require_platform_role,
    require_roles,
)
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.user import User

R = RoleEnum
JOURNAL_A = uuid.uuid4()
JOURNAL_B = uuid.uuid4()


class FakeSession:
    """
    Knows a set of journals and the current user's membership rows
    (journal_id, role). Returns every row of the user, whichever journal
    is asked about, so the dependency's own filtering is exercised.
    """

    def __init__(self, rows, journals=(JOURNAL_A, JOURNAL_B)):
        self.rows = rows
        self.journals = set(journals)

    async def get(self, model, ident):
        assert model is Journal
        return Journal(id=ident, name="J") if ident in self.journals else None

    async def execute(self, _stmt):
        rows = self.rows
        return SimpleNamespace(
            all=lambda: rows,
            scalars=lambda: SimpleNamespace(all=lambda: [r for j, r in rows if j is None]),
        )


def _app(rows, *roles, journals=(JOURNAL_A, JOURNAL_B)):
    app = FastAPI()

    @app.get("/journals/{journal_id}/thing")
    async def thing(access: JournalAccess = Depends(require_journal_role(*roles))):
        return {
            "journal": str(access.journal.id),
            "roles": sorted(r.value for r in access.roles),
            "platform_admin": access.is_platform_admin,
        }

    @app.get("/admin")
    async def admin(user: User = Depends(require_platform_role(R.SUPER_ADMIN))):
        return {"ok": True}

    user = User(id=uuid.uuid4(), email="u@example.org", full_name="U", is_active=True)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: FakeSession(rows, journals)
    return TestClient(app)


# ── require_journal_role ──────────────────────────────────────────────────


def test_missing_journal_is_404():
    client = _app([(None, R.SUPER_ADMIN)], R.JOURNAL_MANAGER, journals=())
    resp = client.get(f"/journals/{JOURNAL_A}/thing")
    assert resp.status_code == 404
    assert resp.json()["detail"]["type"] == "https://aksara.science/errors/not-found"


def test_role_in_this_journal_is_allowed():
    client = _app([(JOURNAL_A, R.JOURNAL_MANAGER)], R.JOURNAL_MANAGER)
    resp = client.get(f"/journals/{JOURNAL_A}/thing")
    assert resp.status_code == 200
    assert resp.json() == {
        "journal": str(JOURNAL_A),
        "roles": ["JOURNAL_MANAGER"],
        "platform_admin": False,
    }


def test_role_in_another_journal_is_403():
    client = _app([(JOURNAL_B, R.JOURNAL_MANAGER)], R.JOURNAL_MANAGER)
    resp = client.get(f"/journals/{JOURNAL_A}/thing")
    assert resp.status_code == 403
    body = resp.json()["detail"]
    assert body["type"] == "https://aksara.science/errors/forbidden"
    assert "JOURNAL_MANAGER" in body["detail"]


def test_wrong_role_in_this_journal_is_403():
    client = _app([(JOURNAL_A, R.REVIEWER)], R.JOURNAL_MANAGER, R.EDITOR_IN_CHIEF)
    assert client.get(f"/journals/{JOURNAL_A}/thing").status_code == 403


def test_roles_are_not_inherited():
    # A manager is not automatically an editor.
    client = _app([(JOURNAL_A, R.JOURNAL_MANAGER)], R.ASSOCIATE_EDITOR)
    assert client.get(f"/journals/{JOURNAL_A}/thing").status_code == 403


def test_super_admin_passes_without_membership():
    client = _app([(None, R.SUPER_ADMIN)], R.JOURNAL_MANAGER)
    resp = client.get(f"/journals/{JOURNAL_A}/thing")
    assert resp.status_code == 200
    assert resp.json()["platform_admin"] is True
    assert resp.json()["roles"] == []


def test_no_roles_at_all_is_403():
    client = _app([], R.ASSOCIATE_EDITOR)
    assert client.get(f"/journals/{JOURNAL_A}/thing").status_code == 403


# ── require_platform_role ─────────────────────────────────────────────────


def test_platform_check_ignores_journal_roles():
    client = _app([(JOURNAL_A, R.JOURNAL_MANAGER)])
    assert client.get("/admin").status_code == 403


def test_platform_check_accepts_platform_role():
    client = _app([(None, R.SUPER_ADMIN)])
    assert client.get("/admin").status_code == 200


def test_require_roles_is_a_deprecated_alias():
    with pytest.warns(DeprecationWarning):
        require_roles(R.SUPER_ADMIN)


# ── permission table (spec R3) ────────────────────────────────────────────


def test_staff_roles():
    assert permissions.STAFF_ROLES == {
        R.JOURNAL_MANAGER,
        R.EDITOR_IN_CHIEF,
        R.ASSOCIATE_EDITOR,
    }


def test_grantable_by_matches_spec():
    assert permissions.GRANTABLE_BY == {
        R.JOURNAL_MANAGER: {R.JOURNAL_MANAGER},
        R.EDITOR_IN_CHIEF: {R.JOURNAL_MANAGER},
        R.ASSOCIATE_EDITOR: {R.JOURNAL_MANAGER, R.EDITOR_IN_CHIEF},
    }


@pytest.mark.parametrize(
    ("caller", "target", "allowed"),
    [
        ({R.JOURNAL_MANAGER}, R.JOURNAL_MANAGER, True),
        ({R.JOURNAL_MANAGER}, R.EDITOR_IN_CHIEF, True),
        ({R.JOURNAL_MANAGER}, R.ASSOCIATE_EDITOR, True),
        ({R.EDITOR_IN_CHIEF}, R.JOURNAL_MANAGER, False),
        ({R.EDITOR_IN_CHIEF}, R.EDITOR_IN_CHIEF, False),
        ({R.EDITOR_IN_CHIEF}, R.ASSOCIATE_EDITOR, True),
        ({R.ASSOCIATE_EDITOR}, R.ASSOCIATE_EDITOR, False),
        ({R.REVIEWER, R.AUTHOR}, R.ASSOCIATE_EDITOR, False),
        (set(), R.JOURNAL_MANAGER, False),
        # Not staff roles: nobody grants them through the staff API.
        ({R.JOURNAL_MANAGER}, R.REVIEWER, False),
        ({R.JOURNAL_MANAGER}, R.AUTHOR, False),
        ({R.JOURNAL_MANAGER}, R.SUPER_ADMIN, False),
        ({R.JOURNAL_MANAGER}, R.PUBLISHER_ADMIN, False),
    ],
)
def test_can_manage_role(caller, target, allowed):
    assert permissions.can_manage_role(caller, target, is_platform_admin=False) is allowed


@pytest.mark.parametrize("target", list(R))
def test_platform_admin_manages_staff_roles_only(target):
    expected = target in permissions.STAFF_ROLES
    assert permissions.can_manage_role(set(), target, is_platform_admin=True) is expected


# ── real queries ──────────────────────────────────────────────────────────

@pytest.fixture
def db(db_session):
    return db_session


async def test_role_queries_against_the_database(db):
    user = User(email="u@example.org", hashed_password="x", full_name="U", is_verified=False)
    a, b = Journal(name="A"), Journal(name="B")
    db.add_all([user, a, b])
    await db.flush()
    db.add_all(
        [
            JournalMembership(user_id=user.id, journal_id=None, role=R.SUPER_ADMIN),
            JournalMembership(user_id=user.id, journal_id=a.id, role=R.JOURNAL_MANAGER),
            JournalMembership(user_id=user.id, journal_id=a.id, role=R.EDITOR_IN_CHIEF),
            JournalMembership(user_id=user.id, journal_id=b.id, role=R.REVIEWER),
        ]
    )
    await db.flush()

    assert await get_platform_roles(db, user.id) == {R.SUPER_ADMIN}
    assert await get_journal_roles(db, user.id, a.id) == {
        R.JOURNAL_MANAGER,
        R.EDITOR_IN_CHIEF,
    }
    assert await get_journal_roles(db, user.id, b.id) == {R.REVIEWER}
    assert await get_journal_roles(db, user.id, uuid.uuid4()) == set()
