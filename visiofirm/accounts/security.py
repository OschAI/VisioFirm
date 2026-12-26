"""Session tokens and the dependencies that resolve them to an account.

One decode path, three ways in: an ``Authorization: Bearer`` header, the
browser's session cookie, and the API-key form in :mod:`visiofirm.api.deps`.
They used to be three copies of the same decode-lookup-construct block, two of
which unpacked an account tuple by position.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import TYPE_CHECKING

import jwt
from fastapi import Request
from jwt import PyJWTError

from visiofirm.accounts import sessions
from visiofirm.accounts.sessions import Session
from visiofirm.accounts.twofactor import require_two_factor_setup
from visiofirm.accounts.user import User, get_user_by_id, signed_in
from visiofirm.config import get_settings
from visiofirm.core.actor import Actor, set_actor
from visiofirm.core.threads import in_thread
from visiofirm.errors import AuthenticationFailed, AuthorizationFailed, TwoFactorRequired
from visiofirm.plugins import registry

ALGORITHM = "HS256"

if TYPE_CHECKING:
    SECRET_KEY: str
else:

    def __getattr__(name: str) -> str:
        """SECRET_KEY, worked out when first asked for: importing this must not need valid settings."""
        if name == "SECRET_KEY":
            return _signing_key()
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


@lru_cache(maxsize=1)
def _signing_key() -> str:
    """What signs the session cookies, the same for as long as the process runs.

    Generated once and persisted with owner-only permissions (see
    Settings.resolve_secret_key); VISIOFIRM_SECRET_KEY supplies your own.
    """
    return get_settings().resolve_secret_key()


def create_access_token(data: dict[str, str], expires_delta: timedelta | None = None) -> str:
    """Mint an access token.

    Always carries an expiry -- callers used to pass ``expires_delta=None``
    and silently get a token that never expired.
    """
    expire = datetime.now(UTC) + (expires_delta or timedelta(days=get_settings().token_ttl_days))
    payload = {**data, "exp": expire, "type": "access_token"}
    return jwt.encode(payload, _signing_key(), algorithm=ALGORITHM)


def session_from_token(token: str) -> tuple[User, Session]:
    """Resolve a session cookie to its account and live session, or refuse the request.

    A token without a ``sid``, or naming a session that was revoked or has
    expired, is refused: signing out has to mean it.
    """
    try:
        payload = jwt.decode(token, _signing_key(), algorithms=[ALGORITHM])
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


def client_ip(request: Request) -> str | None:
    # Not X-Forwarded-For: any client can send it. Behind a trusted proxy the
    # server (uvicorn's proxy headers) has already put the real address here.
    return request.client.host if request.client else None


def refuse_another_site(request: Request) -> None:
    """Refuse a sign-in form that the browser says was sent from another site; a plugin's form asks here too.

    A page elsewhere could sign its visitor in to an account of its own, and have them work in it unawares.
    Origin does not decide: behind a proxy that keeps the host to itself it never fits.
    """
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise AuthenticationFailed("That came from another site; sign in here")


def admit(request: Request, user: User, who: Actor) -> None:
    """Let the caller in, unless a plugin's check refuses, and record who is acting for the rest of the request."""
    for check in registry.account_checks:
        check(user, who)
    set_actor(who)
    request.state.actor = who


def admit_browser(request: Request, token: str) -> tuple[User, Session]:
    """The account and session of a browser that shows this cookie, let in as the person it is."""
    user, session = session_from_token(token)
    require_two_factor_setup(user.id, request.url.path)
    admit(request, user, Actor(user_id=user.id, ip=client_ip(request), channel="web"))
    return user, session


def sid_from_cookie(request: Request) -> str | None:
    """The session id the browser's cookie names, verified, or None."""
    token = request.cookies.get(sessions.COOKIE)
    if not token:
        return None
    try:
        return str(jwt.decode(token, _signing_key(), algorithms=[ALGORITHM])["sid"])
    except (PyJWTError, KeyError):
        return None


async def get_current_user_from_cookie(request: Request) -> User:
    """Authenticate the browser's session cookie."""
    token = request.cookies.get(sessions.COOKIE)
    if not token:
        raise AuthenticationFailed("Not signed in")
    return (await in_thread(lambda: admit_browser(request, token)))[0]


async def current_user_optional(request: Request) -> User | None:
    """The signed-in account, or ``None`` -- never an error.

    The pages that use this choose between a redirect and a dashboard, so a
    missing cookie is an answer rather than a failure. So is an account that a
    plugin's check shuts out.
    """
    try:
        return await get_current_user_from_cookie(request)
    except TwoFactorRequired:
        raise
    except (AuthenticationFailed, AuthorizationFailed):
        return None
