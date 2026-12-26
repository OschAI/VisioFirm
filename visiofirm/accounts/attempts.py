"""How often a password or a second-step code may be tried.

Every way of signing in with something that can be guessed asks here first, a plugin's included::

    attempt = attempts.begin(request, "ldap", username)  # raises TooManyAttempts
    if the password is right:
        attempt.right()
    else:
        attempt.wrong()  # then refuse, in the same words whatever was wrong
    # attempt.cancel() when neither is known: the directory did not answer

A few wrong tries are free; from then on each one doubles the wait before the next. A browser that
the account has signed in on before (:mod:`visiofirm.accounts.browsers`) has a count of its own, so
nobody else can make it wait. All other tries are counted three times:

* the account from one address, which is the one that stops a guesser soon;
* the account from anywhere, against a guesser with many addresses;
* the address, against one who tries many accounts.

All counts forget as time goes by, and none locks anything for good. Names that nobody has are counted
like any other, and a username and the email address of the same account apart: a count they shared
would tell that they belong together, and so that the account exists.
"""

from __future__ import annotations

import ipaddress
import logging
import math
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from fastapi import Request

from visiofirm import events
from visiofirm.accounts import browsers
from visiofirm.core import netguard
from visiofirm.core.actor import Actor, acting_as
from visiofirm.core.hashing import hash_secret
from visiofirm.db import attempts as counts
from visiofirm.db.attempts import Rule
from visiofirm.errors import TooManyAttempts

logger = logging.getLogger(__name__)

HERE = Rule(free=5, forget=timedelta(minutes=10), longest=timedelta(minutes=15))
ACCOUNT = Rule(free=20, forget=timedelta(minutes=5), longest=timedelta(minutes=5))
ADDRESS = Rule(free=50, forget=timedelta(minutes=1), longest=timedelta(minutes=1))
SHARED_BY = 10  # so many times more are free where a whole team may be behind one proxy
KEPT = timedelta(days=1)  # by then every count has forgotten what it can hold
PRUNE_EVERY = 3600.0
LIMITS = {
    "browser": "account from a browser it knows",
    "here": "account from this address",
    "account": "account",
    "address": "address",
}
FORWARDED = ("x-forwarded-for", "x-real-ip", "forwarded")
_pruned_at = float("-inf")


def _address(request: Request) -> tuple[str | None, bool]:
    """Where the try comes from, and whether that may be a proxy which many people share.

    As everywhere, uvicorn has put a trusted proxy's word here already (``FORWARDED_ALLOW_IPS``). A
    header it did not follow comes from another proxy, or from a visitor who made it up.
    """
    host = request.client.host if request.client else None
    if host is None or not any(name in request.headers for name in FORWARDED):
        return host, False
    try:
        behind = netguard.is_local(ipaddress.ip_address(host))
    except ValueError:
        return host, False
    named = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",")]
    if not behind or host in named:
        return host, False
    logger.warning("Sign-in from behind %s, a proxy that FORWARDED_ALLOW_IPS does not name", host)
    return host, True


def _network(address: str) -> str:
    """One IPv6 customer has a whole /64 to try from."""
    try:
        found = ipaddress.ip_address(address)
    except ValueError:
        return address
    return str(ipaddress.ip_network((found, 64), strict=False)) if found.version == 6 else address


def _too_many(seconds: int) -> TooManyAttempts:
    minutes = math.ceil(seconds / 60)
    wait = f"{seconds} seconds" if seconds < 60 else f"{minutes} minute{'s' if minutes > 1 else ''}"
    refused = TooManyAttempts(f"Too many wrong attempts; try again in {wait}", retry_after=seconds)
    refused.retry_after = seconds
    return refused


@dataclass(frozen=True, slots=True)
class Attempt:
    """A try that was let through, counted as a wrong one until told otherwise."""

    kind: str
    account: str | None  # for the audit trail; None when nobody has that name
    ip: str | None
    rules: dict[str, tuple[str, Rule]]  # what each key counts: "browser", "here", "account" or "address"
    failures: dict[str, float]  # of the keys this try was counted on

    def right(self) -> None:
        """The account starts afresh; its address keeps the wrong tries on other accounts."""
        address = [key for key in self.failures if self.rules[key][0] == "address"]
        counts.give_back(address)
        counts.forget([key for key in self.failures if key not in address])

    def cancel(self) -> None:
        """Whether it was right could not be told."""
        counts.give_back(list(self.failures))

    def wrong(self) -> None:
        """Tell the audit trail when the next try has to wait."""
        for key, failures in self.failures.items():
            what, rule = self.rules[key]
            wait = rule.wait(failures)
            if wait and not rule.wait(failures - 1):
                with acting_as(Actor(ip=self.ip, channel="web")):
                    events.emit(
                        "user.sign_in_limited",
                        target=self.account,
                        step=self.kind,
                        limit=LIMITS[what],
                        wait_seconds=math.ceil(wait.total_seconds()),
                    )


def prune() -> None:
    """Drop the counts that have forgotten everything; when the server starts, and hourly as people sign in."""
    global _pruned_at
    _pruned_at = time.monotonic()
    counts.prune(older_than=datetime.now(UTC) - KEPT)


def begin(
    request: Request, kind: str, name: str, *, user_id: int | None = None, account: str | None = None
) -> Attempt:
    """Count a try to sign in as ``name``, or raise :class:`TooManyAttempts` when it comes too soon.

    ``kind`` tells what is tried ("password", "code", "ldap"): each has counts of its own. ``name`` is
    what the person typed. ``user_id`` and ``account`` (the username) are the account's, when there is
    one; without ``user_id`` no browser is known.
    """
    if time.monotonic() - _pruned_at > PRUNE_EVERY:
        prune()
    address, shared = _address(request)
    browser = browsers.recognised(request, user_id)
    asked: dict[str, tuple[str, Rule]] = {}

    def count(what: str, rule: Rule, *parts: str) -> None:
        asked[hash_secret("\n".join((kind, what, *parts)))] = (what, rule)

    if browser is not None:
        count("browser", HERE, browser, str(user_id))
    else:
        who = name.strip().casefold()
        count("account", ACCOUNT, who)
        if address is not None:
            network, often = _network(address), SHARED_BY if shared else 1
            count("here", replace(HERE, free=HERE.free * often), network, who)
            count("address", replace(ADDRESS, free=ADDRESS.free * often), network)
    failures, wait = counts.take({key: rule for key, (_, rule) in asked.items()}, datetime.now(UTC))
    if wait:
        raise _too_many(math.ceil(wait.total_seconds()))
    return Attempt(kind, account, address, asked, failures)
