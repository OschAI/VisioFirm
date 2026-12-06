"""Session tokens and the dependencies that resolve them to an account.

One decode path, three ways in: an ``Authorization: Bearer`` header, the
browser's session cookie, and the API-key form in :mod:`visiofirm.api.deps`.
They used to be three copies of the same decode-lookup-construct block, two of
which unpacked an account tuple by position.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWTError

from visiofirm.config import get_settings
from visiofirm.errors import AuthenticationFailed
from visiofirm.models.user import User, get_user_by_id

_settings = get_settings()

# The signing key is generated once and persisted with owner-only permissions
# (see Settings.resolve_secret_key).  It used to be overwritten on the next
# line by the literal "VISIOFIRM_SECRET", which let anyone mint a session
# cookie for any account.  Set VISIOFIRM_SECRET_KEY to supply your own.
SECRET_KEY = _settings.resolve_secret_key()

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = _settings.token_ttl_days

security = HTTPBearer()


def create_access_token(data: dict[str, str], expires_delta: timedelta | None = None) -> str:
    """Mint an access token.

    Always carries an expiry -- callers used to pass ``expires_delta=None``
    and silently get a token that never expired.
    """
    payload = dict(data)
    expire = datetime.now(UTC) + (expires_delta or timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS))
    payload.update({"exp": expire, "type": "access_token"})
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def user_from_token(token: str) -> User:
    """Resolve a signed token to its account, or refuse the request."""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except PyJWTError as exc:
        raise AuthenticationFailed("Invalid or expired credentials") from exc

    try:
        subject = int(payload.get("sub", ""))
    except (TypeError, ValueError) as exc:
        raise AuthenticationFailed("Invalid or expired credentials") from exc

    account = get_user_by_id(subject)
    if account is None:
        raise AuthenticationFailed("Account no longer exists")
    return User.of(account)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> User:
    """Authenticate a bearer token."""
    return user_from_token(credentials.credentials)


async def get_current_user_from_cookie(request: Request) -> User:
    """Authenticate the browser's session cookie."""
    token = request.cookies.get("access_token")
    if not token:
        raise AuthenticationFailed("Not signed in")
    return user_from_token(token)
