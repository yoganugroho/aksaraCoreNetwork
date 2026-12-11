"""
Tokens minted for the same user in the same second must differ. Without a
jti, a refresh within a second of login re-issues the token it just
blacklisted, and a re-login right after logout gets a revoked access token.
"""
from app.core.security import create_access_token, create_refresh_token, decode_token


def test_refresh_tokens_are_unique_within_a_second():
    assert create_refresh_token("u") != create_refresh_token("u")


def test_access_tokens_are_unique_within_a_second():
    assert create_access_token("u") != create_access_token("u")


def test_tokens_carry_jti():
    assert decode_token(create_refresh_token("u"))["jti"]
