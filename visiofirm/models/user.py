"""Accounts, as the rest of the application sees them.

Storage lives in :mod:`visiofirm.db.accounts`; this module is the small
in-memory shape the routes, the templates and the CLI pass around.

Both types here are frozen dataclasses on purpose. The account used to be an
eight-element tuple whose order was documented in a comment, and six call
sites unpacked it positionally -- including the two that authenticate a
request, where `row[2]` (the password hash) was skipped by index. Reordering
one column would have silently signed people in as each other.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from visiofirm.db.accounts import Account, UserUpdate, get_account_store
from visiofirm.errors import AuthenticationFailed


@dataclass(frozen=True, slots=True)
class User:
    """The signed-in account, as routes and templates see it.

    Deliberately narrower than :class:`~visiofirm.db.accounts.Account`: it
    carries no password hash, so a template cannot render one by accident.
    """

    id: int
    username: str
    first_name: str
    last_name: str
    email: str
    company: str
    api_key: str | None = None

    @classmethod
    def of(cls, account: Account) -> User:
        return cls(
            id=account.id,
            username=account.username,
            first_name=account.first_name,
            last_name=account.last_name,
            email=account.email,
            company=account.company,
            api_key=account.api_key,
        )

    @property
    def avatar(self) -> str:
        return f"{self.first_name[0]}.{self.last_name[0]}" if self.first_name and self.last_name else ""


def signed_in(account: Account) -> User:
    """The account as the caller of a request, refused when an administrator disabled it."""
    if account.disabled:
        raise AuthenticationFailed("This account is disabled; ask an administrator")
    return User.of(account)


def init_db() -> None:
    """Bring the database up to date. Safe to call repeatedly."""
    from visiofirm.db.schema import migrate

    migrate()


def create_user(
    first_name: str, last_name: str, username: str, email: str, password: str, company: str = ""
) -> bool:
    """Register an account, returning whether the name and email were free."""
    return (
        get_account_store().create_user(
            first_name=first_name,
            last_name=last_name,
            username=username,
            email=email,
            password=password,
            company=company,
        )
        is not None
    )


def update_user(user_id: int, changes: UserUpdate) -> bool:
    return get_account_store().update_user(user_id, changes)


def generate_api_key(user_id: int) -> str:
    return get_account_store().rotate_api_key(user_id)


def get_user_by_username(username: str) -> Account | None:
    return get_account_store().by_username(username)


def get_user_by_email(email: str) -> Account | None:
    return get_account_store().by_email(email)


def get_user_by_id(user_id: int) -> Account | None:
    return get_account_store().by_id(user_id)


def get_user_by_api_key(api_key: str) -> Account | None:
    return get_account_store().by_api_key(api_key) if api_key else None


def initials_of(user_ids: Iterable[int | None]) -> dict[int, str]:
    """Display initials of the annotators that have a full name, for a list of things they did."""
    return {
        account.id: f"{account.first_name[0]}.{account.last_name[0]}"
        for account in get_account_store().by_ids({i for i in user_ids if i is not None})
        if account.first_name and account.last_name
    }


def user_initials(user_id: int | None) -> str | None:
    """Display initials for an annotator, or ``None`` when unknown."""
    return initials_of([user_id]).get(user_id) if user_id is not None else None


__all__ = [
    "Account",
    "User",
    "UserUpdate",
    "create_user",
    "generate_api_key",
    "get_user_by_api_key",
    "get_user_by_email",
    "get_user_by_id",
    "get_user_by_username",
    "init_db",
    "initials_of",
    "update_user",
    "user_initials",
]
