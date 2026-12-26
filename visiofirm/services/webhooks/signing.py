"""What a receiver knows a delivery by: an HMAC of its body with the webhook's own secret."""

from __future__ import annotations

import hashlib
import hmac
import secrets

from visiofirm.core import secretbox
from visiofirm.errors import ValidationFailed


def sign_payload(secret: str, body: bytes) -> str:
    """``sha256=<hex>``: the HMAC-SHA256 a receiver verifies against the raw body."""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def new_secret() -> tuple[str, str]:
    """A signing secret, and the sealed form that is stored."""
    secret = f"whsec_{secrets.token_urlsafe(32)}"
    sealed = secretbox.seal(secret)
    if sealed is None or len(sealed) > 512:
        raise ValidationFailed("Could not seal the webhook secret")
    return secret, sealed
