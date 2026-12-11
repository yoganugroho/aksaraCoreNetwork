"""
Action token service (SPEC-notifications R3, task B3). DB-backed: needs
`make infra`.
"""
import asyncio
import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models import ActionToken
from app.services.action_tokens import (
    DEFAULT_ACTION_TOKEN_TTL,
    TokenInvalid,
    issue_action_token,
    peek_action_token,
    redeem_action_token,
    revoke_action_tokens,
)

PURPOSE = "review_invitation"


async def _issue(db, *, subject_id=None, purpose=PURPOSE, **kwargs):
    subject_id = subject_id or uuid.uuid4()
    token = issue_action_token(
        db, purpose=purpose, subject_id=subject_id, email="r@example.org", **kwargs
    )
    await db.commit()
    return token, subject_id


async def _row(db) -> ActionToken:
    return (await db.execute(select(ActionToken))).scalar_one()


def test_default_ttl_is_14_days():
    assert DEFAULT_ACTION_TOKEN_TTL == timedelta(days=14)


async def test_issue_stores_only_the_hash(db_session):
    token, subject_id = await _issue(db_session)
    row = await _row(db_session)

    assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token not in {row.token_hash, row.purpose, row.email, str(row.subject_id)}
    assert (row.purpose, row.subject_id, row.email) == (PURPOSE, subject_id, "r@example.org")
    assert row.used_at is None and row.revoked_at is None
    expected = datetime.now(UTC) + DEFAULT_ACTION_TOKEN_TTL
    assert abs(row.expires_at - expected) < timedelta(minutes=1)


async def test_token_is_32_random_bytes_url_safe(db_session):
    token, _ = await _issue(db_session)
    other, _ = await _issue(db_session)
    assert token != other
    assert len(token) == 43  # base64url of 32 bytes, unpadded
    assert set(token) <= set(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    )


async def test_redeem_works_once(db_session):
    token, subject_id = await _issue(db_session)

    row = await redeem_action_token(db_session, token=token, purpose=PURPOSE)
    await db_session.commit()
    assert row.subject_id == subject_id
    assert row.used_at is not None

    with pytest.raises(TokenInvalid):
        await redeem_action_token(db_session, token=token, purpose=PURPOSE)


async def test_concurrent_redeems_only_one_wins(db_session):
    token, _ = await _issue(db_session)
    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)

    async def attempt():
        async with sessions() as s:
            try:
                await redeem_action_token(s, token=token, purpose=PURPOSE)
                await s.commit()
                return True
            except TokenInvalid:
                return False

    assert sorted(await asyncio.gather(attempt(), attempt())) == [False, True]


async def test_custom_ttl(db_session):
    await _issue(db_session, expires_in=timedelta(hours=1))
    row = await _row(db_session)
    assert abs(row.expires_at - (datetime.now(UTC) + timedelta(hours=1))) < timedelta(
        minutes=1
    )


async def _expire(db):
    await db.execute(
        update(ActionToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db.commit()


async def _revoke(db):
    await db.execute(update(ActionToken).values(revoked_at=datetime.now(UTC)))
    await db.commit()


async def _use(db):
    await db.execute(update(ActionToken).values(used_at=datetime.now(UTC)))
    await db.commit()


@pytest.mark.parametrize("check", ["redeem", "peek"])
@pytest.mark.parametrize(
    "spoil, purpose, token_override",
    [
        (_expire, PURPOSE, None),
        (_revoke, PURPOSE, None),
        (_use, PURPOSE, None),
        (None, "coauthor_confirmation", None),  # wrong purpose
        (None, PURPOSE, "not-a-real-token"),  # unknown
        (None, PURPOSE, ""),
    ],
    ids=["expired", "revoked", "used", "wrong-purpose", "unknown", "empty"],
)
async def test_invalid_tokens_raise_the_same_error(
    db_session, check, spoil, purpose, token_override
):
    token, _ = await _issue(db_session)
    if spoil:
        await spoil(db_session)
    fn = redeem_action_token if check == "redeem" else peek_action_token

    with pytest.raises(TokenInvalid) as info:
        await fn(db_session, token=token if token_override is None else token_override, purpose=purpose)
    # One message for every case, so callers can't leak which one it was.
    assert str(info.value) == "Invalid or expired link."
    assert token not in str(info.value)


async def test_peek_does_not_mark_used(db_session):
    token, subject_id = await _issue(db_session)

    row = await peek_action_token(db_session, token=token, purpose=PURPOSE)
    assert row.subject_id == subject_id
    assert row.used_at is None
    await db_session.commit()

    # Still redeemable afterwards.
    await redeem_action_token(db_session, token=token, purpose=PURPOSE)


async def test_revoke_only_open_tokens_for_that_subject(db_session):
    token_a, subject = await _issue(db_session)
    token_b, _ = await _issue(db_session, subject_id=subject)
    used, _ = await _issue(db_session, subject_id=subject)
    await redeem_action_token(db_session, token=used, purpose=PURPOSE)
    other_subject, _ = await _issue(db_session)
    other_purpose, _ = await _issue(
        db_session, subject_id=subject, purpose="coauthor_confirmation"
    )
    await db_session.commit()

    count = await revoke_action_tokens(db_session, purpose=PURPOSE, subject_id=subject)
    await db_session.commit()

    assert count == 2
    for t in (token_a, token_b):
        with pytest.raises(TokenInvalid):
            await peek_action_token(db_session, token=t, purpose=PURPOSE)
    await peek_action_token(db_session, token=other_subject, purpose=PURPOSE)
    await peek_action_token(
        db_session, token=other_purpose, purpose="coauthor_confirmation"
    )
    # A second revoke finds nothing left to revoke.
    assert await revoke_action_tokens(db_session, purpose=PURPOSE, subject_id=subject) == 0
