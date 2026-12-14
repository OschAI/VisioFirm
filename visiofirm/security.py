"""Session tokens and the dependencies that resolve them to an account.

One decode path, three ways in: an ``Authorization: Bearer`` header, the
browser's session cookie, and the API-key form in :mod:`visiofirm.api.deps`.
They used to be three copies of the same decode-lookup-construct block, two of
which unpacked an account tuple by position.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Request
from jwt import PyJWTError

from visiofirm import sessions
from visiofirm.admin import require_two_factor_setup
from visiofirm.config import get_settings
from visiofirm.errors import AuthenticationFailed
from visiofirm.models.user import User, get_user_by_id, signed_in
from visiofirm.sessions import Session

_settings = get_settings()

# The signing key is generated once and persisted with owner-only permissions
# (see Settings.resolve_secret_key).  It used to be overwritten on the next
# line by the literal "VISIOFIRM_SECRET", which let anyone mint a session
# cookie for any account.  Set VISIOFIRM_SECRET_KEY to supply your own.
SECRET_KEY = _settings.resolve_secret_key()

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = _settings.token_ttl_days


def create_access_token(data: dict[str, str], expires_delta: timedelta | None = None) -> str:
    """Mint an access token.

    Always carries an expiry -- callers used to pass ``expires_delta=None``
    and silently get a token that never expired.
    """
    payload = dict(data)
    expire = datetime.now(UTC) + (expires_delta or timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS))
    payload.update({"exp": expire, "type": "access_token"})
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def session_from_token(token: str) -> tuple[User, Session]:
    """Resolve a session cookie to its account and live session, or refuse the request.

    A token without a ``sid``, or naming a session that was revoked or has
    expired, is refused: signing out has to mean it.
    """
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        subject = int(payload.get("sub", ""))
        sid = str(payload["sid"])
    except (PyJWTError, KeyError, TypeError, ValueError) as exc:
        raise AuthenticationFailed("Invalid or expired credentials") from exc

    session = sessions.live(sid, subject)
    if session is None:
        raise AuthenticationFailed("Signed out; sign in again")
    account = get_user_by_id(subject)
    if account is None:
        raise AuthenticationFailed("Account no longer exists")
    return signed_in(account), session


def user_from_token(token: str) -> User:
    """Resolve a session cookie to its account, or refuse the request."""
    return session_from_token(token)[0]


def sid_from_cookie(request: Request) -> str | None:
    """The session id the browser's cookie names, verified, or None."""
    token = request.cookies.get(sessions.COOKIE)
    if not token:
        return None
    try:
        return str(jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])["sid"])
    except (PyJWTError, KeyError):
        return None


async def get_current_user_from_cookie(request: Request) -> User:
    """Authenticate the browser's session cookie."""
    token = request.cookies.get(sessions.COOKIE)
    if not token:
        raise AuthenticationFailed("Not signed in")
    user = user_from_token(token)
    require_two_factor_setup(user.id, request.url.path)
    return user
