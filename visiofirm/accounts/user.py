"""Accounts, as the rest of the application sees them.

Storage lives in :mod:`visiofirm.db.users`; this module is the small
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

from visiofirm.accounts.passwords import check_new_password, hash_password
from visiofirm.core.names import initials
from visiofirm.db.users import Account, get_account_store
from visiofirm.errors import AuthenticationFailed, ValidationFailed


@dataclass(frozen=True, slots=True)
class User:
    """The signed-in account, as routes and templates see it.

    Deliberately narrower than :class:`~visiofirm.db.users.Account`: it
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
        return initials(self.first_name, self.last_name) or ""


@dataclass(frozen=True, slots=True)
class UserUpdate:
    """The fields a profile edit may change. ``None`` means "leave alone"."""

    first_name: str | None = None
    last_name: str | None = None
    email: str | None = None
    company: str | None = None
    password: str | None = None


def signed_in(account: Account) -> User:
    """The account as the caller of a request, refused when an administrator disabled it."""
    if account.disabled:
        raise AuthenticationFailed("This account is disabled; ask an administrator")
    return User.of(account)


def init_db() -> None:
    """Bring the database up to date. Safe to call repeatedly."""
    from visiofirm.db.schema import migrate

    migrate()


def check_new_account(username: str, email: str, password: str) -> None:
    """Refuse what a person may not choose for an account that they make.

    A single sign-on or a directory names the people it knows itself, often by an address.
    """
    if "@" in username and username.lower() != email.lower():
        raise ValidationFailed("A username can be an email address only if it is your own", username=username)
    check_new_password(password)


def is_username_of_another(email: str, user_id: int | None = None) -> bool:
    """Whether somebody else goes by this address, so that nobody may take it to receive what is meant for them."""
    holder = get_account_store().by_username(email)
    return holder is not None and holder.id != user_id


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
            password_hash=hash_password(password),
            company=company,
        )
        is not None
    )


def update_user(user_id: int, changes: UserUpdate) -> bool:
    """Apply a profile edit. Unset fields are left alone."""
    return get_account_store().update_user(
        user_id,
        first_name=changes.first_name,
        last_name=changes.last_name,
        email=changes.email,
        company=changes.company,
        password_hash=None if changes.password is None else hash_password(changes.password),
    )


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
    """Display initials of the annotators that have a name, for a list of things they did."""
    accounts = get_account_store().by_ids({i for i in user_ids if i is not None})
    shown = {account.id: initials(account.first_name, account.last_name) for account in accounts}
    return {user_id: letters for user_id, letters in shown.items() if letters}


def user_initials(user_id: int | None) -> str | None:
    """Display initials for an annotator, or ``None`` when unknown."""
    return initials_of([user_id]).get(user_id) if user_id is not None else None


__all__ = [
    "Account",
    "User",
    "UserUpdate",
    "check_new_account",
    "create_user",
    "generate_api_key",
    "get_user_by_api_key",
    "get_user_by_email",
    "get_user_by_id",
    "get_user_by_username",
    "init_db",
    "initials_of",
    "is_username_of_another",
    "update_user",
    "user_initials",
]
