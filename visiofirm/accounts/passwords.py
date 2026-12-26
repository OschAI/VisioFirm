"""Password hashing: argon2id, with bcrypt hashes upgraded as people sign in.

New hashes are argon2id (``argon2-cffi``'s defaults, the parameters RFC 9106
recommends). Hashes stored by earlier versions are bcrypt (``$2b$``): they
still verify, and :func:`needs_rehash` tells the sign-in path to replace them
with argon2id the next time the password is typed, since that is the only
moment the plain password is known.
"""

from __future__ import annotations

import secrets

import bcrypt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from visiofirm.errors import ValidationFailed
from visiofirm.schemas.security import LEAST_PASSWORD

_argon2 = PasswordHasher()

# The hash of a password nobody has: checked for a name without an account, whose answer
# would come sooner than the others' and so tell that there is none.
NO_ACCOUNT = _argon2.hash(secrets.token_urlsafe(32))

# bcrypt hashes at most 72 bytes and raises on anything longer; legacy hashes
# were made from the truncated bytes, so verification truncates the same way.
_BCRYPT_MAX_BYTES = 72


def check_new_password(password: str) -> None:
    """Refuse a password that is too short to be set now, wherever a person sets one."""
    if len(password) < LEAST_PASSWORD:
        raise ValidationFailed(f"A password has at least {LEAST_PASSWORD} characters")


def hash_password(password: str) -> str:
    """Hash a password for storage (argon2id)."""
    return _argon2.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    """Check a password against a stored argon2id or bcrypt hash. Malformed hashes verify as False."""
    if hashed.startswith("$2"):
        try:
            return bcrypt.checkpw(password.encode("utf-8")[:_BCRYPT_MAX_BYTES], hashed.encode("ascii"))
        except (ValueError, TypeError):
            return False
    try:
        return _argon2.verify(hashed, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(hashed: str) -> bool:
    """Whether a hash that just verified should be replaced: bcrypt, or argon2 with old parameters."""
    return hashed.startswith("$2") or _argon2.check_needs_rehash(hashed)
