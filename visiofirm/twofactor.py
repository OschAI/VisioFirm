"""Two-step sign-in: authenticator-app codes (TOTP) and single-use recovery codes.

Enrolment is two calls: :func:`begin` stores an unconfirmed secret and returns
what the authenticator app needs; :func:`confirm` checks the first code the
app shows, switches the second step on and hands out the recovery codes.

A code is accepted once (the time step is recorded) and ten wrong codes in a
row lock the second step for fifteen minutes, so six digits cannot be guessed
at leisure. Secrets are encrypted at rest; recovery codes are stored as
hashes, like passwords, and shown once.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pyotp
import segno
from sqlalchemy import delete, func, insert, select, update

from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import as_utc, recovery_code, user_totp
from visiofirm.errors import AuthenticationFailed, Conflict, NotFound, ValidationFailed
from visiofirm.secretbox import open_, seal

ISSUER = "VisioFirm"
RECOVERY_CODES = 10
MAX_FAILURES = 10
LOCKOUT = timedelta(minutes=15)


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
    return hashlib.sha256(code.replace("-", "").strip().lower().encode()).hexdigest()


def _new_codes(user_id: int) -> list[str]:
    """Replace the account's recovery codes with fresh ones, returned once."""
    codes = [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}" for _ in range(RECOVERY_CODES)]
    with transaction() as conn:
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
    with transaction() as conn:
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
        conn.execute(
            update(user_totp)
            .where(user_totp.c.user_id == user_id)
            .values(confirmed_at=datetime.now(UTC), last_step=step, failures=0)
        )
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

    Raises :class:`AuthenticationFailed` while the account is locked out.
    """
    now = datetime.now(UTC)
    with transaction() as conn:
        row = conn.execute(select(user_totp).where(user_totp.c.user_id == user_id)).first()
        if row is None or row.confirmed_at is None:
            return False
        if row.locked_until is not None and as_utc(row.locked_until) > now:
            raise AuthenticationFailed("Too many wrong codes; try again in a few minutes")
        step = _matching_step(open_(row.secret), code)
        if step is not None and step > row.last_step:
            conn.execute(
                update(user_totp)
                .where(user_totp.c.user_id == user_id)
                .values(last_step=step, failures=0, locked_until=None)
            )
            return True
        used = conn.execute(
            update(recovery_code)
            .where(
                recovery_code.c.user_id == user_id,
                recovery_code.c.code_hash == _hash(code),
                recovery_code.c.used_at.is_(None),
            )
            .values(used_at=now)
        ).rowcount
        if used:
            conn.execute(update(user_totp).where(user_totp.c.user_id == user_id).values(failures=0))
            return True
        failures = row.failures + 1
        conn.execute(
            update(user_totp)
            .where(user_totp.c.user_id == user_id)
            .values(
                failures=0 if failures >= MAX_FAILURES else failures,
                locked_until=now + LOCKOUT if failures >= MAX_FAILURES else None,
            )
        )
    return False


def regenerate_codes(user_id: int) -> list[str]:
    if not status(user_id).enabled:
        raise Conflict("Turn two-step sign-in on first")
    return _new_codes(user_id)


def disable(user_id: int) -> None:
    with transaction() as conn:
        conn.execute(delete(user_totp).where(user_totp.c.user_id == user_id))
        conn.execute(delete(recovery_code).where(recovery_code.c.user_id == user_id))
