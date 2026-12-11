"""Startup refuses known or broken keys outside debug (security review M1)."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

GOOD_SECRET = "a" * 64
GOOD_FERNET = "7Mdc1oBLRfIg57N-V5C894LKOLyKavcPI4T_xWPgGiE="


def _settings(**values):
    base = {
        "_env_file": None,
        "database_url": "postgresql+asyncpg://x/y",
        "debug": False,
        "secret_key": GOOD_SECRET,
        "encryption_key": GOOD_FERNET,
    }
    return Settings(**{**base, **values})


def test_good_keys_start():
    assert _settings().secret_key == GOOD_SECRET


@pytest.mark.parametrize(
    "secret",
    ["CHANGE_ME_generate_with_openssl_rand_hex_32", "short", "x" * 31],
)
def test_placeholder_or_short_secret_key_is_refused(secret):
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        _settings(secret_key=secret)


@pytest.mark.parametrize("key", ["", "CHANGE_ME_generate_with_fernet", "x" * 30])
def test_missing_or_invalid_encryption_key_is_refused(key):
    with pytest.raises(ValidationError, match="ENCRYPTION_KEY"):
        _settings(encryption_key=key)


def test_debug_allows_dev_keys():
    s = _settings(debug=True, secret_key="dev", encryption_key="")
    assert s.secret_key == "dev"
