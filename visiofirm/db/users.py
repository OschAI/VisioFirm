"""The accounts of the people and programs that sign in.

A password arrives here as its hash: :mod:`visiofirm.accounts` makes and checks them.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Column, String, func, insert, or_, select, update
from sqlalchemy.engine import RowMapping

from visiofirm.core.filenames import is_lost_in_an_address
from visiofirm.core.hashing import hash_secret
from visiofirm.db.engine import among, connection, lock_rows, transaction
from visiofirm.db.tables import _now, service_account, users
from visiofirm.errors import AlreadyStored, LimitExceeded, ValidationFailed


@dataclass(frozen=True, slots=True)
class Account:
    """One row of ``users``, including the password hash.

    The hash is here because sign-in needs it; :class:`visiofirm.accounts.user.User`
    is the narrower shape everything else receives.
    """

    id: int
    username: str
    email: str
    password_hash: str
    first_name: str
    last_name: str
    company: str
    api_key: str | None
    created_at: datetime | None = None
    disabled: bool = False


def _account(row: RowMapping) -> Account:
    return Account(
        id=row["id"],
        username=row["username"],
        email=row["email"],
        password_hash=row["password_hash"],
        first_name=row["first_name"],
        last_name=row["last_name"],
        company=row["company"] or "",
        api_key=row["api_key"],
        created_at=row["created_at"],
        disabled=row["disabled_at"] is not None,
    )


def _check_lengths(said: Mapping[str, str]) -> None:
    """Refuse a text that its column has no room for: SQLite would keep it all the same."""
    for name, value in said.items():
        kind = users.c[name].type
        if isinstance(kind, String) and kind.length is not None and len(value) > kind.length:
            title = name.replace("_", " ").capitalize()
            raise LimitExceeded(f"{title}: {kind.length} characters at most", field=name)


class AccountStore:
    """Reads and writes for accounts."""

    def create_user(
        self,
        *,
        first_name: str,
        last_name: str,
        username: str,
        email: str,
        password_hash: str,
        company: str = "",
    ) -> int | None:
        """Register an account, returning its id or ``None`` if it is taken."""
        if is_lost_in_an_address(username):
            raise ValidationFailed("A username cannot be only dots", username=username)
        said = {
            "first_name": first_name,
            "last_name": last_name,
            "username": username,
            "email": email,
            "company": company or "",
        }
        _check_lengths(said)
        new = insert(users).values(
            **said,
            password_hash=password_hash,
            # Accounts from before the tours existed are not new to the app: only these get the offer.
            preferences=json.dumps({"offer_tour": True}),
        )
        try:
            with transaction() as conn:
                made = conn.execute(new).inserted_primary_key
        except AlreadyStored:  # the username or the email
            return None
        return int(made[0]) if made else None

    def _one(
        self, column: Column[str] | Column[int] | Column[str | None], value: str | int
    ) -> Account | None:
        with connection() as conn:
            row = conn.execute(select(users).where(column == value)).mappings().first()
        return _account(row) if row else None

    def by_id(self, user_id: int) -> Account | None:
        return self._one(users.c.id, user_id)

    def by_ids(self, user_ids: Collection[int]) -> list[Account]:
        if not user_ids:
            return []
        with connection() as conn:
            rows = conn.execute(select(users).where(among(users.c.id, user_ids))).mappings().all()
        return [_account(row) for row in rows]

    def is_service(self, user_id: int) -> bool:
        """An account of an organisation's program, not of a person."""
        with connection() as conn:
            found = conn.execute(
                select(service_account.c.id).where(service_account.c.user_id == user_id)
            ).first()
        return found is not None

    def hold(self, user_ids: Collection[int]) -> None:
        """Whoever else holds one of them, or changes it, waits until the enclosing transaction has ended."""
        with transaction() as conn:
            lock_rows(conn, users.c.id, user_ids)

    def by_username(self, username: str) -> Account | None:
        return self._one(users.c.username, username)

    def by_email(self, email: str) -> Account | None:
        return self._one(users.c.email, email)

    def all_named(self, said: str) -> list[Account]:
        """Whoever has this username or email address, the one that is meant first.

        They can be two: an address is meant for its owner, though somebody may carry it as a
        username, and a username for its holder, though somebody may have put it as their address.
        """
        by_username, by_email = self.by_username(said), self.by_email(said)
        found = [by_email, by_username] if "@" in said else [by_username, by_email]
        if by_username == by_email:
            found.pop()
        return [account for account in found if account is not None]

    def named(self, said: str) -> Account | None:
        """Whom a person means who types a username or an email address."""
        return next(iter(self.all_named(said)), None)

    def by_name(self, name: str) -> Account | None:
        """Whoever has this username or email, in either case."""
        needle = name.lower()
        named = or_(func.lower(users.c.username) == needle, func.lower(users.c.email) == needle)
        with connection() as conn:
            row = conn.execute(select(users).where(named)).mappings().first()
        return _account(row) if row else None

    def by_api_key(self, api_key: str) -> Account | None:
        return self._one(users.c.api_key, hash_secret(api_key))

    def has_any(self) -> bool:
        """Whether somebody has an account here: the first one is made on other terms."""
        with connection() as conn:
            return conn.execute(select(users.c.id).limit(1)).first() is not None

    def users(self) -> list[Account]:
        with connection() as conn:
            rows = conn.execute(select(users).order_by(users.c.id)).mappings().all()
        return [_account(row) for row in rows]

    def update_user(
        self,
        user_id: int,
        *,
        first_name: str | None = None,
        last_name: str | None = None,
        email: str | None = None,
        company: str | None = None,
        password_hash: str | None = None,
    ) -> bool:
        """Change what is given; ``None`` leaves a value as it is."""
        given = {
            "first_name": first_name,
            "last_name": last_name,
            "email": email,
            "company": company,
            "password_hash": password_hash,
        }
        values = {field: value for field, value in given.items() if value is not None}
        if not values:
            return False
        _check_lengths(values)
        with transaction() as conn:
            result = conn.execute(update(users).where(users.c.id == user_id).values(**values))
            return result.rowcount > 0

    # ------------------------------------------------------------- preferences
    def preferences(self, user_id: int) -> str | None:
        """What the person set for themselves, as JSON; ``None`` without any, or without the account."""
        with connection() as conn:
            return conn.execute(select(users.c.preferences).where(users.c.id == user_id)).scalar_one_or_none()

    def change_preferences(self, user_id: int, edit: Callable[[str | None], str | None]) -> None:
        """Store what ``edit`` makes of them.

        The row is locked before it is read, so two changes made at once are both
        kept. A write that changes nothing takes that lock on SQLite as well,
        which has no ``SELECT ... FOR UPDATE``.
        """
        mine = update(users).where(users.c.id == user_id)
        with transaction() as conn:
            before = conn.execute(
                mine.values(preferences=users.c.preferences).returning(users.c.preferences)
            ).scalar_one_or_none()
            conn.execute(mine.values(preferences=edit(before)))

    # ------------------------------------------------------------------ access
    def rotate_api_key(self, user_id: int) -> str:
        """A new key, returned once: only its hash is stored.

        Prefixed like access tokens: a bare token_urlsafe starts with "-" one
        time in 64, and ``visiofirm login --token`` then read it as an option.
        Keys issued before keep working; the hash covers the whole key.
        """
        key = "vfk_" + secrets.token_urlsafe(32)
        with transaction() as conn:
            conn.execute(update(users).where(users.c.id == user_id).values(api_key=hash_secret(key)))
        return key

    def set_disabled(self, user_id: int, disabled: bool) -> None:
        """Stop an account signing in and using its tokens, or let it again."""
        with transaction() as conn:
            conn.execute(
                update(users).where(users.c.id == user_id).values(disabled_at=_now() if disabled else None)
            )

    def set_password_hash(self, user_id: int, password_hash: str) -> None:
        """Store an already computed hash (an argon2id upgrade at sign-in)."""
        with transaction() as conn:
            conn.execute(update(users).where(users.c.id == user_id).values(password_hash=password_hash))


_store = AccountStore()


def get_account_store() -> AccountStore:
    """The process-wide store. Stateless: the engine carries the connection."""
    return _store
