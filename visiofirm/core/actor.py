"""Who is acting on this request: a person, an agent, or a service account.

Set once at the edge (the auth dependency, the agent loop, the scheduler) and
read wherever a write records provenance or an event is emitted, so neither
needs the information threaded through every call.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import Literal

from visiofirm.errors import AuthorizationFailed

# How a request came in: the browser's session, an API key or token (scripts,
# the SDK), a token an MCP client holds, the command line, or the server itself.
Channel = Literal["web", "api", "mcp", "cli", "system"]
# What the audit trail says an action came through: a channel, or an agent.
Via = Literal[Channel, "agent"]


@dataclass(frozen=True, slots=True)
class Actor:
    user_id: int | None = None
    # "human" | "agent" | "service"
    kind: str = "human"
    session_id: str | None = None
    ip: str | None = None
    # Scopes of the token the request came with; None means unrestricted
    # (a session cookie or the account's own API key).
    scopes: frozenset[str] | None = None
    # Project folders the token may open; None means any the user can.
    projects: frozenset[str] | None = None
    channel: Channel = "system"
    extra: dict[str, object] = field(default_factory=dict)
    # The account is a service account, also where the request is marked as an agent's.
    of_service: bool = False

    @property
    def origin(self) -> str:
        """The provenance string written on annotations this actor creates."""
        if self.kind == "agent" and self.session_id:
            return f"agent:{self.session_id}"
        if self.kind == "service":
            return f"service:{self.user_id}"
        return "human"

    @property
    def via(self) -> Via:
        """Where an audited action came from: the channel, or "agent" for the in-app assistant."""
        if self.kind == "agent" and self.channel != "mcp":
            return "agent"
        return self.channel

    @property
    def is_agent(self) -> bool:
        """An AI agent: the in-app assistant, or an MCP client's token."""
        return self.kind == "agent" or self.channel == "mcp"

    @property
    def token_id(self) -> int | None:
        """The access token it came with; None for a session, the account's own API key and the server itself."""
        found = self.extra.get("token_id")
        return found if isinstance(found, int) else None

    @property
    def is_person(self) -> bool:
        """The person of the account: signed in, or with a key or token they made for themselves."""
        if self.is_agent or self.is_service:
            return False
        return self.extra.get("token_kind") in (None, "pat")

    @property
    def is_service(self) -> bool:
        """A service account, whatever it does: nobody is there to be asked."""
        return self.of_service or self.kind == "service"

    def allows(self, scope: str) -> bool:
        return self.scopes is None or scope in self.scopes or "admin" in self.scopes


# Where nothing set an actor: the server itself, a test or a plugin.
_NOBODY = Actor()
_current: ContextVar[Actor] = ContextVar("visiofirm_actor", default=_NOBODY)


def current() -> Actor:
    return _current.get()


def for_user(user_id: int) -> Actor:
    """Who a job started now works for: the caller, or ``user_id`` where nothing set one (a test, a plugin)."""
    who = current()
    if who.user_id is not None:
        return who
    return replace(who, user_id=user_id, channel="web" if who.channel == "system" else who.channel)


def set_actor(actor: Actor) -> None:
    _current.set(actor)


def require_scope(scope: str) -> None:
    """Refuse a token that was not granted ``scope``; a session or the account's API key has them all."""
    who = current()
    if not who.allows(scope):
        detail = "This token is read-only" if scope == "write" else f"This token lacks the {scope} scope"
        raise AuthorizationFailed(detail, scopes=sorted(who.scopes or ()))


def require_every_project(detail: str) -> None:
    """Refuse a token limited to some projects what reaches beyond them: its organisation, new projects."""
    if current().projects is not None:
        raise AuthorizationFailed(detail)


@contextmanager
def acting_as(actor: Actor | None = None, *, channel: Channel | None = None) -> Iterator[Actor]:
    """Run a block as ``actor`` (the current one when left out), through ``channel`` when given."""
    chosen = actor or current()
    if channel is not None:
        chosen = replace(chosen, channel=channel)
    token = _current.set(chosen)
    try:
        yield chosen
    finally:
        _current.reset(token)
