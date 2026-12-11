"""
Secrets at rest (BYOK keys, Crossref passwords, DOAJ keys): Fernet
(AES-128-CBC with HMAC-SHA256) under `ENCRYPTION_KEY`. Moved here from the
AI provider service (tasks/indexing X9) so every module encrypts the same way.
"""

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


def _fernet() -> Fernet:
    return Fernet(settings.encryption_key.encode())


def encrypt_secret(value: str) -> str:
    """The value encrypted, as a base64 string."""
    return _fernet().encrypt(value.encode()).decode()


def decrypt_secret(token: str) -> str:
    """The stored value. Raises ValueError if it was tampered with."""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Stored secret is corrupted or tampered.") from exc
