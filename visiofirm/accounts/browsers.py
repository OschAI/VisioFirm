"""Which browsers have signed in as an account before, so that strangers' guesses do not make them wait.

Signing in leaves a cookie with a random id and a signature that ties the id to the account. The
account is only in what is signed, so the cookie says nothing about the person, and it signs nobody
in: it gives its browser a count of its own (:mod:`visiofirm.accounts.attempts`). A changed password
and signing out everywhere end it, signing out of one browser does not.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta

from fastapi import Request
from fastapi.responses import Response

from visiofirm.accounts.passwords import NO_ACCOUNT
from visiofirm.config import get_settings
from visiofirm.db import settings as settings_store
from visiofirm.db.users import get_account_store

COOKIE = "vf_browser"
TTL = timedelta(days=400)  # the longest browsers keep one; each sign-in starts it again
_EPOCH = "known_browsers"  # the setting that changes when all of an account's browsers are forgotten


def _signature(browser: str, user_id: int) -> str:
    account = get_account_store().by_id(user_id)
    epoch = settings_store.get("user", user_id, _EPOCH, "")
    signed = "\n".join(
        (COOKIE, browser, str(user_id), str(epoch), account.password_hash if account else NO_ACCOUNT)
    )
    return hmac.new(get_settings().resolve_secret_key().encode(), signed.encode(), hashlib.sha256).hexdigest()


def remember(response: Response, user_id: int, browser: str | None = None) -> None:
    """Note on this browser that ``user_id`` has signed in on it.

    An id it had before keeps its count: a new one is only for who has just proved who they are.
    """
    browser = browser or secrets.token_urlsafe(16)
    response.set_cookie(
        COOKIE,
        f"{browser}.{_signature(browser, user_id)}",
        max_age=int(TTL.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=get_settings().secure_cookies,
    )


def recognised(request: Request, user_id: int | None) -> str | None:
    """The id of a browser that ``user_id`` has signed in on; None for any other.

    Without an account it does the same work, so that the time it takes does not tell.
    """
    browser, _, signature = request.cookies.get(COOKIE, "").partition(".")
    if not signature:
        return None
    right = hmac.compare_digest(_signature(browser, user_id or 0).encode(), signature.encode())
    return browser if right and user_id is not None else None


def forget_all(user_id: int) -> None:
    """End what every browser of the account was given."""
    settings_store.put("user", user_id, _EPOCH, secrets.token_hex(8))
