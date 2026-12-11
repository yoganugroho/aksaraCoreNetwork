"""
Bootstrapping SUPER_ADMIN (app.cli.grant_admin) and exposing roles on
GET /auth/me. No DB: sessions are faked.
"""
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.cli import grant_admin as cli
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models.domain_event import ActorType, DomainEvent
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.user import User


def _user(email="admin@example.org"):
    return User(
        id=uuid.uuid4(),
        email=email,
        full_name="Ada Admin",
        expertise_keywords=[],
        is_verified=True,
        is_active=True,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


class FakeCliSession:
    """Records writes; answers the membership lookup and delete."""

    def __init__(self, has_role: bool):
        self.has_role = has_role
        self.added = []
        self.committed = False
        self.statements = []

    async def execute(self, stmt):
        self.statements.append(stmt)
        if stmt.is_delete:
            return SimpleNamespace(rowcount=1 if self.has_role else 0)
        existing = uuid.uuid4() if self.has_role else None
        return SimpleNamespace(scalar_one_or_none=lambda: existing)

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        self.committed = True


@pytest.fixture
def known_user(monkeypatch):
    user = _user()

    async def get_by_email(self, email):
        return user if email.lower() == user.email else None

    monkeypatch.setattr(cli.UserRepository, "get_by_email", get_by_email)
    return user


async def test_grant_adds_platform_wide_super_admin(known_user):
    db = FakeCliSession(has_role=False)
    assert await cli.grant_super_admin(db, "Admin@Example.org") is True
    [membership, event] = db.added
    assert isinstance(membership, JournalMembership)
    # SPEC-events R7: a platform event by SYSTEM
    assert isinstance(event, DomainEvent)
    assert (event.type, event.journal_id, event.actor_type) == (
        "journal_access.platform_admin.granted",
        None,
        ActorType.SYSTEM,
    )
    assert event.payload == {"user_id": str(known_user.id)}
    assert membership.user_id == known_user.id
    assert membership.role == RoleEnum.SUPER_ADMIN
    assert membership.journal_id is None
    assert db.committed


async def test_grant_is_idempotent(known_user):
    db = FakeCliSession(has_role=True)
    assert await cli.grant_super_admin(db, known_user.email) is False
    assert db.added == []


async def test_revoke_reports_whether_anything_changed(known_user):
    assert await cli.revoke_super_admin(FakeCliSession(has_role=True), known_user.email) is True
    assert await cli.revoke_super_admin(FakeCliSession(has_role=False), known_user.email) is False


async def test_unknown_email_raises(known_user):
    with pytest.raises(cli.UserNotFoundError):
        await cli.grant_super_admin(FakeCliSession(has_role=False), "nobody@example.org")


def test_main_exits_nonzero_for_unknown_user(monkeypatch, capsys):
    async def fake_run(email, revoke):
        raise cli.UserNotFoundError(email)

    monkeypatch.setattr(cli, "_run", fake_run)
    assert cli.main(["nobody@example.org"]) == 1
    assert "Register first" in capsys.readouterr().err


class FakeRoleSession:
    """Answers the platform-role query with a fixed role list, and the
    journal-memberships query with no rows."""

    def __init__(self, roles):
        self.roles = roles

    async def execute(self, stmt):
        rows = [] if "JOIN journals" in str(stmt) else self.roles
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))


@pytest.mark.parametrize(
    "roles,expected",
    [
        ([], []),
        ([RoleEnum.SUPER_ADMIN], ["SUPER_ADMIN"]),
        ([RoleEnum.REVIEWER, RoleEnum.AUTHOR], ["AUTHOR", "REVIEWER"]),
    ],
)
def test_auth_me_exposes_roles(roles, expected):
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: _user()
    app.dependency_overrides[get_db] = lambda: FakeRoleSession(roles)
    resp = TestClient(app).get("/auth/me")
    assert resp.status_code == 200, resp.text
    assert resp.json()["roles"] == expected
