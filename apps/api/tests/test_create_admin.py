"""
First admin for a fresh install (app.cli.create_admin), against the real
database: the account is created with a usable password and SUPER_ADMIN,
and an existing account keeps its password.
"""
import pytest
from sqlalchemy import select

from app.cli.create_admin import create_admin
from app.core.security import hash_password, verify_password
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.user import User


async def _is_super_admin(db, user_id) -> bool:
    rows = await db.execute(
        select(JournalMembership).where(
            JournalMembership.user_id == user_id,
            JournalMembership.role == RoleEnum.SUPER_ADMIN,
            JournalMembership.journal_id.is_(None),
        )
    )
    return len(rows.scalars().all()) == 1


async def _by_email(db, email):
    return (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()


async def test_creates_the_account_with_super_admin(db_session):
    created = await create_admin(
        db_session, "Owner@Example.org", "Owner", lambda: "Str0ngPassword"
    )

    assert created is True
    user = await _by_email(db_session, "owner@example.org")
    assert user is not None and user.is_active
    assert verify_password("Str0ngPassword", user.hashed_password)
    assert await _is_super_admin(db_session, user.id)


async def test_existing_account_keeps_its_password(db_session):
    db_session.add(
        User(
            email="owner@example.org",
            hashed_password=hash_password("Original1Password"),
            full_name="Owner",
            is_verified=False,
        )
    )
    await db_session.commit()

    def never_asked():
        raise AssertionError("password must not be asked for an existing account")

    created = await create_admin(db_session, "owner@example.org", "Someone Else", never_asked)

    assert created is False
    user = await _by_email(db_session, "owner@example.org")
    assert verify_password("Original1Password", user.hashed_password)
    assert user.full_name == "Owner"
    assert await _is_super_admin(db_session, user.id)
    # Running it again changes nothing.
    assert await create_admin(db_session, "owner@example.org", "Owner", never_asked) is False
    assert await _is_super_admin(db_session, user.id)


@pytest.mark.parametrize("password", ["short1A", "nouppercase1", "NoDigitsHere"])
async def test_weak_password_creates_nothing(db_session, password):
    with pytest.raises(ValueError):
        await create_admin(db_session, "owner@example.org", "Owner", lambda: password)

    assert await _by_email(db_session, "owner@example.org") is None


# ── events (SPEC-events R7, task E6) ──────────────────────────────────────

from app.cli.grant_admin import grant_super_admin, revoke_super_admin  # noqa: E402
from app.models import ActorType, DomainEvent  # noqa: E402


async def _events(db):
    rows = await db.execute(select(DomainEvent).order_by(DomainEvent.seq))
    return [(e.type, e.journal_id, e.actor_type, e.actor_id, e.payload) for e in rows.scalars()]


async def test_create_admin_emits_a_platform_event_by_system(db_session):
    await create_admin(db_session, "owner@example.org", "Owner", lambda: "Str0ngPassw0rd")
    user = await _by_email(db_session, "owner@example.org")
    assert await _events(db_session) == [
        (
            "journal_access.platform_admin.granted",
            None,
            ActorType.SYSTEM,
            None,
            {"user_id": str(user.id)},
        )
    ]


async def test_grant_and_revoke_emit_only_when_something_changed(db_session):
    db_session.add(User(email="ada@example.org", hashed_password="x", full_name="Ada"))
    await db_session.commit()
    user = await _by_email(db_session, "ada@example.org")

    assert await grant_super_admin(db_session, "ada@example.org") is True
    assert await grant_super_admin(db_session, "ada@example.org") is False
    assert await revoke_super_admin(db_session, "ada@example.org") is True
    assert await revoke_super_admin(db_session, "ada@example.org") is False

    assert [(t, a) for t, _, a, _, _ in await _events(db_session)] == [
        ("journal_access.platform_admin.granted", ActorType.SYSTEM),
        ("journal_access.platform_admin.revoked", ActorType.SYSTEM),
    ]
    assert all(p == {"user_id": str(user.id)} for *_, p in await _events(db_session))
