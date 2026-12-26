"""Two-step sign-in: authenticator-app codes (TOTP) and single-use recovery codes.

Enrolment is two calls: :func:`begin` stores an unconfirmed secret and returns
what the authenticator app needs; :func:`confirm` checks the first code the
app shows, switches the second step on and hands out the recovery codes.

A code is accepted once (the time step is recorded), and how often one may be
tried is limited by :mod:`visiofirm.accounts.attempts`. Secrets are encrypted at rest; recovery codes are stored as
hashes, like passwords, and shown once.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pyotp
import segno
from sqlalchemy import Connection, delete, func, insert, select, update

from visiofirm.core.hashing import hash_secret
from visiofirm.core.secretbox import open_, seal
from visiofirm.db import settings as settings_store
from visiofirm.db.engine import connection, lock_rows, transaction
from visiofirm.db.tables import recovery_code, user_totp, users
from visiofirm.errors import Conflict, NotFound, TwoFactorRequired, ValidationFailed

ISSUER = "VisioFirm"
RECOVERY_CODES = 10

# The install setting that asks every account for two-step sign-in.
REQUIRE_TWO_FACTOR = "require_two_factor"
# What an account without two-step sign-in may still reach when the install
# requires it: the page and the API calls that set it up, and signing out.
# Not /api/v1/me/tokens: a token minted now would skip the requirement.
TWO_FACTOR_SETUP = (
    "/settings/security",
    "/auth/",
    "/api/v1/me/2fa",
    "/api/v1/me/password",
    "/api/v1/me/sessions",
    "/api/v1/me/preferences",
    "/api/v1/me/shortcuts",
)


@dataclass(frozen=True, slots=True)
class Enrolment:
    """What an authenticator app needs: the secret, as text and as a QR code."""

    secret: str
    uri: str
    qr_svg: str


@dataclass(frozen=True, slots=True)
class Status:
    enabled: bool
    recovery_codes_left: int


def _hash(code: str) -> str:
    return hash_secret(code.replace("-", "").strip().lower())


@contextmanager
def _holding(user_id: int) -> Iterator[Connection]:
    """One transaction at a time for an account, so that two do not each store what the other cannot see."""
    with transaction() as conn:
        lock_rows(conn, users.c.id, [user_id])
        yield conn


def _new_codes(user_id: int) -> list[str]:
    """Replace the account's recovery codes with fresh ones, returned once."""
    codes = [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}" for _ in range(RECOVERY_CODES)]
    with _holding(user_id) as conn:
        conn.execute(delete(recovery_code).where(recovery_code.c.user_id == user_id))
        conn.execute(insert(recovery_code), [{"user_id": user_id, "code_hash": _hash(c)} for c in codes])
    return codes


def status(user_id: int) -> Status:
    with connection() as conn:
        confirmed = conn.execute(
            select(user_totp.c.confirmed_at).where(user_totp.c.user_id == user_id)
        ).scalar()
        left = conn.execute(
            select(func.count())
            .select_from(recovery_code)
            .where(recovery_code.c.user_id == user_id, recovery_code.c.used_at.is_(None))
        ).scalar_one()
    return Status(enabled=confirmed is not None, recovery_codes_left=left if confirmed else 0)


def begin(user_id: int, account_name: str) -> Enrolment:
    """Start (or restart) enrolment with a new secret."""
    if status(user_id).enabled:
        raise Conflict("Two-step sign-in is already on; turn it off first to change the app")
    secret = pyotp.random_base32()
    with _holding(user_id) as conn:
        conn.execute(delete(user_totp).where(user_totp.c.user_id == user_id))
        conn.execute(insert(user_totp).values(user_id=user_id, secret=seal(secret)))
    uri = pyotp.TOTP(secret).provisioning_uri(name=account_name, issuer_name=ISSUER)
    return Enrolment(secret=secret, uri=uri, qr_svg=segno.make(uri, error="m").svg_inline(scale=5))


def confirm(user_id: int, code: str) -> list[str]:
    """Switch two-step sign-in on with the app's first code; returns the recovery codes."""
    with connection() as conn:
        row = conn.execute(select(user_totp).where(user_totp.c.user_id == user_id)).first()
    if row is None:
        raise NotFound("Start enrolment first")
    if row.confirmed_at is not None:
        raise Conflict("Two-step sign-in is already on")
    step = _matching_step(open_(row.secret), code)
    if step is None:
        raise ValidationFailed("That code is not right; check the time on your phone and try again")
    with transaction() as conn:
        switched = conn.execute(
            update(user_totp)
            .where(user_totp.c.user_id == user_id, user_totp.c.confirmed_at.is_(None))
            .values(confirmed_at=datetime.now(UTC), last_step=step)
        )
    if switched.rowcount == 0:  # another request was first: its codes are the ones to keep
        raise Conflict("Two-step sign-in is already on")
    return _new_codes(user_id)


def _matching_step(secret: str | None, code: str) -> int | None:
    """The time step ``code`` belongs to, allowing one step of clock drift either way."""
    if secret is None or not code.strip().isdigit():
        return None
    totp = pyotp.TOTP(secret)
    now = datetime.now(UTC)
    for drift in (0, -1, 1):
        at = now + timedelta(seconds=drift * totp.interval)
        if secrets.compare_digest(totp.at(at), code.strip()):
            return int(at.timestamp()) // totp.interval
    return None


def verify(user_id: int, code: str) -> bool:
    """Check a second-step code: an app code or an unused recovery code.

    Whoever offers this to people limits the tries with :func:`visiofirm.accounts.attempts.begin`.
    """
    now = datetime.now(UTC)
    with transaction() as conn:
        row = conn.execute(select(user_totp).where(user_totp.c.user_id == user_id)).first()
        if row is None or row.confirmed_at is None:
            return False
        step = _matching_step(open_(row.secret), code)
        if step is not None and step > row.last_step:
            unused = (user_totp.c.user_id == user_id, user_totp.c.last_step < step)
            # Of two requests with the same code at once, the second finds the step taken.
            return conn.execute(update(user_totp).where(*unused).values(last_step=step)).rowcount > 0
        used = conn.execute(
            update(recovery_code)
            .where(
                recovery_code.c.user_id == user_id,
                recovery_code.c.code_hash == _hash(code),
                recovery_code.c.used_at.is_(None),
            )
            .values(used_at=now)
        ).rowcount
        return used > 0


def regenerate_codes(user_id: int) -> list[str]:
    if not status(user_id).enabled:
        raise Conflict("Turn two-step sign-in on first")
    return _new_codes(user_id)


def disable(user_id: int) -> None:
    with _holding(user_id) as conn:
        conn.execute(delete(user_totp).where(user_totp.c.user_id == user_id))
        conn.execute(delete(recovery_code).where(recovery_code.c.user_id == user_id))


def require_two_factor_setup(user_id: int, path: str) -> None:
    """Refuse a signed-in browser everything but setting up two-step sign-in, when the install requires it."""
    required = bool(settings_store.install_get(REQUIRE_TWO_FACTOR, False))
    if path == "/api/v1/me" or path.startswith(TWO_FACTOR_SETUP) or not required:
        return
    if not status(user_id).enabled:
        raise TwoFactorRequired(
            "This install requires two-step sign-in: set it up under Settings > Security first"
        )
