"""Browser sessions: one row per signed-in browser, revocable.

The session cookie is still a signed token, but it names a ``user_session``
row, and the row must be live for the cookie to work. That is what lets an
account list where it is signed in, sign one browser out, or sign out
everywhere after a password change: a bare signed cookie stays valid until it
expires whatever the server thinks.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import Request
from fastapi.responses import Response
from sqlalchemy import Row, insert, select, update

from visiofirm.accounts import browsers
from visiofirm.accounts.user import signed_in
from visiofirm.config import get_settings
from visiofirm.db.engine import connection, transaction, write_if_free
from visiofirm.db.tables import user_session
from visiofirm.db.users import get_account_store
from visiofirm.errors import NotFound

COOKIE = "access_token"
Method = Literal["password", "passkey", "sso"]

# last_seen_at is a convenience for the session list, not an audit trail: one
# write a minute per browser is plenty.
_TOUCH_EVERY = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class Session:
    id: int
    user_id: int
    method: str
    ip: str | None
    user_agent: str | None
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime


def _session(row: Row[tuple[object, ...]]) -> Session:
    return Session(
        row.id,
        row.user_id,
        row.method,
        row.ip,
        row.user_agent,
        row.created_at,
        row.last_seen_at,
        row.expires_at,
    )


def _client(request: Request) -> tuple[str | None, str | None]:
    ip = request.client.host if request.client else None
    return ip, (request.headers.get("user-agent") or "")[:255] or None


def start(response: Response, request: Request, user_id: int, method: Method) -> None:
    """Sign ``user_id`` in on this browser: a session row and the cookie naming it.

    Every way of signing in ends here, so this is where a disabled account is refused.
    """
    from visiofirm.accounts.security import create_access_token

    account = get_account_store().by_id(user_id)
    if account is None:
        raise NotFound("No such account", user_id=user_id)
    signed_in(account)

    settings = get_settings()
    ttl = timedelta(days=settings.token_ttl_days)
    sid = secrets.token_urlsafe(32)
    ip, agent = _client(request)
    with transaction() as conn:
        conn.execute(
            insert(user_session).values(
                sid=sid,
                user_id=user_id,
                method=method,
                ip=ip,
                user_agent=agent,
                expires_at=datetime.now(UTC) + ttl,
            )
        )
    response.set_cookie(
        key=COOKIE,
        value=create_access_token({"sub": str(user_id), "sid": sid}, ttl),
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookies,
        max_age=int(ttl.total_seconds()),
    )
    browsers.remember(response, user_id)


def end(response: Response, sid: str | None) -> None:
    """Sign this browser out: revoke its row and drop the cookie."""
    if sid:
        with transaction() as conn:
            conn.execute(
                update(user_session)
                .where(user_session.c.sid == sid, user_session.c.revoked_at.is_(None))
                .values(revoked_at=datetime.now(UTC))
            )
    response.delete_cookie(COOKIE, httponly=True, samesite="lax", secure=get_settings().secure_cookies)


def live(sid: str, user_id: int) -> Session | None:
    """The session ``sid`` names when it is still valid for ``user_id``."""
    now = datetime.now(UTC)
    with connection() as conn:
        row = conn.execute(
            select(user_session).where(
                user_session.c.sid == sid,
                user_session.c.user_id == user_id,
                user_session.c.revoked_at.is_(None),
            )
        ).first()
    if row is None:
        return None
    found = _session(row)
    if found.expires_at <= now:
        return None
    if now - found.last_seen_at > _TOUCH_EVERY:
        write_if_free(update(user_session).where(user_session.c.id == found.id).values(last_seen_at=now))
    return found


def of_user(user_id: int) -> list[Session]:
    """The account's live sessions, most recently used first."""
    now = datetime.now(UTC)
    with connection() as conn:
        rows = conn.execute(
            select(user_session)
            .where(user_session.c.user_id == user_id, user_session.c.revoked_at.is_(None))
            .order_by(user_session.c.last_seen_at.desc())
        ).all()
    return [s for s in map(_session, rows) if s.expires_at > now]


def revoke(user_id: int, session_id: int) -> None:
    with transaction() as conn:
        result = conn.execute(
            update(user_session)
            .where(user_session.c.id == session_id, user_session.c.user_id == user_id)
            .values(revoked_at=datetime.now(UTC))
        )
    if result.rowcount == 0:
        raise NotFound("No such session", session=session_id)


def revoke_all(user_id: int, *, keep: int | None = None) -> int:
    """Sign the account out everywhere, except the session ``keep``. Returns how many ended.

    No browser is known afterwards, the kept one included until it is remembered again.
    """
    browsers.forget_all(user_id)
    query = update(user_session).where(user_session.c.user_id == user_id, user_session.c.revoked_at.is_(None))
    if keep is not None:
        query = query.where(user_session.c.id != keep)
    with transaction() as conn:
        return conn.execute(query.values(revoked_at=datetime.now(UTC))).rowcount
