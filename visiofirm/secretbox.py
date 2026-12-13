"""Encrypt small secrets at rest (LLM API keys, webhook headers).

Fernet with a key derived from the install's signing secret, so a database
dump alone does not hand out the provider keys stored in it.
"""

from __future__ import annotations

import base64

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


def _fernet() -> Fernet:
    from visiofirm.config import get_settings

    secret = get_settings().resolve_secret_key().encode()
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"visiofirm-secretbox", info=b"v1").derive(secret)
    return Fernet(base64.urlsafe_b64encode(key))


def seal(value: str | None) -> str | None:
    if not value:
        return None
    return _fernet().encrypt(value.encode()).decode()


def open_(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        return None
