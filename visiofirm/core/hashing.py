"""What is stored in place of a secret handed out once."""

from __future__ import annotations

import hashlib


def hash_secret(raw: str) -> str:
    """The secret's SHA-256, so a leaked table grants nothing."""
    return hashlib.sha256(raw.encode()).hexdigest()
