"""Password hashing.

bcrypt directly rather than through passlib.  passlib's last release was 2020,
it imports the ``crypt`` module that Python 3.13 removed, and it cannot drive
bcrypt >= 4.1 at all -- it reads ``bcrypt.__about__``, which that release
deleted -- which is why ``bcrypt`` sat pinned at 4.0.1.

The stored format is unchanged: standard 60-character ``$2b$`` bcrypt, so
existing accounts keep working untouched.
"""

from __future__ import annotations

import bcrypt

# bcrypt hashes at most 72 bytes and raises on anything longer.  passlib used
# to swallow that; truncating explicitly keeps the behaviour predictable
# instead of turning a long passphrase into a 500.
MAX_PASSWORD_BYTES = 72


def _encode(password: str) -> bytes:
    return password.encode("utf-8")[:MAX_PASSWORD_BYTES]


def hash_password(password: str) -> str:
    """Hash a password for storage."""
    return bcrypt.hashpw(_encode(password), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, hashed: str) -> bool:
    """Check a password against a stored hash. Malformed hashes verify as False."""
    try:
        return bcrypt.checkpw(_encode(password), hashed.encode("ascii"))
    except (ValueError, TypeError):
        return False
