"""Extension points, and the loader that fills them from installed plugins.

A plugin is a callable registered under the ``visiofirm.plugins`` entry-point
group (or named in ``VISIOFIRM_PLUGINS`` as ``module:function``). It receives
the :data:`registry` and adds to whichever hooks it needs. Core code calls
the hooks and never imports a plugin, so every hook has a no-op default.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pkgutil import resolve_name
from typing import TYPE_CHECKING, Literal, Protocol, Unpack

from typing_extensions import TypedDict

if TYPE_CHECKING:
    from argparse import ArgumentParser, _SubParsersAction
    from enum import Enum

    from fastapi import APIRouter, FastAPI, Request
    from fastapi.params import Depends
    from markupsafe import Markup

    from visiofirm.accounts.user import User
    from visiofirm.agent.llm import Provider
    from visiofirm.agent.tools import Tool, ToolContext
    from visiofirm.core.actor import Actor

from visiofirm.errors import AuthorizationFailed, PluginIncomplete

logger = logging.getLogger(__name__)

# (token, request) -> (user, actor) when the plugin recognises the token.
Authenticator = Callable[[str, "Request"], "tuple[User, Actor] | None"]


@dataclass(frozen=True, slots=True)
class Refused:
    """An authorizer's no that says why, as a sentence for the person who asked."""

    reason: str


# What a project is opened to do, where reading and writing do not say it all: every name that an authorizer is
# asked about. "export" may come without ``write``, the others are writes. None is any other reading or writing.
ProjectAction = Literal[
    "annotate",  # be given images to annotate
    "branch",  # annotate on a branch, and not on main
    "media",  # add or delete images, videos, scenes and what comes with them
    "export",  # take the dataset, or files in bulk, out of VisioFirm
    "settings",  # change how the project works: its workflow, layout, name and webhooks
    "review",  # accept, reject and hand out work
    "approve",  # let a branch into main: asked by plugins alone
    "admin",  # change classes, tasks, fields and the guide
]

# (folder, user_id, write, action) -> True allow, False or Refused deny, None no opinion.
ProjectAuthorizer = Callable[[str, int, bool, ProjectAction | None], bool | Refused | None]


class StorageBackend(Protocol):
    """Object storage that keeps media; local paths are its cache. See :mod:`visiofirm.storage`.

    ``fetch_to`` writes the file kept for ``path`` to ``target``, whose folder exists: a place that
    nobody else reads, so it needs no care about being seen half written. It raises
    ``FileNotFoundError`` when the storage has no such file, and for a path that is not the storage's
    to keep; anything else it raises is taken for an outage.

    ``delete_many`` removes the files kept for all these paths, in as few calls as it can, and answers those
    that it still has, each with the reason. One that it never had, or that is not its to keep, is no failure.
    It raises for an outage; and where it is known already that nothing can be deleted, as the storage could
    not be opened, it does so when it is given no path at all.
    """

    def fetch_to(self, path: str, target: str) -> None: ...
    def upload(self, path: str) -> None: ...
    def delete_many(self, paths: Sequence[str]) -> Mapping[str, str]: ...


def require_whole_storage() -> None:
    """Refuse to start with a plugin's storage that lacks a method, rather than fail at the first picture."""
    storage = registry.storage
    lacking = [name for name in ("fetch_to", "upload", "delete_many") if name not in dir(storage)]
    if storage is not None and lacking:
        kind = type(storage)
        raise PluginIncomplete(
            f"The plugin {kind.__module__.partition('.')[0]} does not fit this version of VisioFirm: its object "
            f"storage, {kind.__qualname__}, lacks {', '.join(f'{name}()' for name in lacking)}. "
            "Update the plugin, or remove it to start without object storage"
        )


@dataclass(slots=True)
class LoginProvider:
    key: str
    label: str
    url: str


def _no_features(name: str) -> bool:
    return False


@dataclass(slots=True)
class NavItem:
    label: str
    url: str
    feature: str | None = None  # shown only while a plugin enables this feature
    icon: str = "circle"
    admin_only: bool = False


@dataclass(frozen=True, slots=True)
class SettingsPanel:
    """A card at the end of a project's settings page. Provisional: its form may still change.

    ``body`` is shown as text unless it is ``Markup``, whose ``format`` escapes what goes into it.
    ``script`` is the address of a module of the plugin's own, loaded after the page's.
    """

    key: str  # the card is #plugin-<key>
    title: str
    body: str | Markup
    icon: str = "puzzle-piece"
    script: str | None = None


class RouterOptions(TypedDict, total=False):
    """How a plugin's router is mounted: arguments of FastAPI's ``include_router``."""

    prefix: str
    tags: list[str | Enum]
    dependencies: list[Depends]
    include_in_schema: bool


class OfferedProvider(TypedDict, total=False):
    """An endpoint a plugin offers; ``managed`` hides those people added themselves."""

    managed: bool
    provider: Provider


@dataclass(slots=True)
class Registry:
    plugins: list[str] = field(default_factory=list)
    routers: list[tuple[APIRouter, RouterOptions]] = field(default_factory=list)
    app_setup: list[Callable[[FastAPI], None]] = field(default_factory=list)
    # When the server starts, and when a ``visiofirm worker`` does, before its first job. Both have
    # ``app.state.jobs`` and ``app.state.settings``; ``app.state.worker`` tells them apart.
    startup: list[Callable[[FastAPI], None]] = field(default_factory=list)
    shutdown: list[Callable[[FastAPI], None]] = field(default_factory=list)
    authenticators: list[Authenticator] = field(default_factory=list)
    # (user, actor) -> None, or raise AuthenticationFailed: deprovisioned
    # accounts (SCIM), IP allow-lists. Runs on every authenticated request.
    account_checks: list[Callable[[User, Actor], None]] = field(default_factory=list)
    project_authorizers: list[ProjectAuthorizer] = field(default_factory=list)
    login_providers: list[Callable[[], list[LoginProvider]]] = field(default_factory=list)
    nav_items: list[NavItem] = field(default_factory=list)
    # (folder, user_id) -> a card for that project's settings page, or None. Provisional.
    settings_panels: list[Callable[[str, int], SettingsPanel | None]] = field(default_factory=list)
    # (folder, user_id) -> whether they must have read the current guide before they annotate;
    # asked at each change, so it should answer fast. Provisional.
    guide_first: list[Callable[[str, int], bool]] = field(default_factory=list)
    # Called per request so org-defined tools appear.
    tool_providers: list[Callable[[ToolContext | None], list[Tool]]] = field(default_factory=list)
    # Agent policy: (context, tool name) -> "allow" | "deny" | "approve" | None
    # In the chat "allow" also skips the question that would come before a call (see Tool.needs_a_person).
    tool_policies: list[Callable[[ToolContext, str], str | None]] = field(default_factory=list)
    # LLM gateway: (context) -> what the user may pick from.
    provider_sources: list[Callable[[ToolContext], list[OfferedProvider]]] = field(default_factory=list)
    # Before an LLM call: (context, provider dict) -> raise to refuse.
    llm_guards: list[Callable[[ToolContext, dict[str, object]], None]] = field(default_factory=list)
    # Each adds subcommands to the ``visiofirm`` CLI's subparsers.
    cli_commands: list[Callable[[_SubParsersAction[ArgumentParser]], None]] = field(default_factory=list)
    # A media storage backend replacing local-only storage.
    storage: StorageBackend | None = None
    # Opens that storage, None where there is none. Asked when a server or a worker starts, before the start hooks,
    # and by :func:`visiofirm.storage.open_storage` in a command or script. A storage that is set up and cannot
    # be opened is to be answered as one that raises, or its files would be taken for lost.
    open_storage: Callable[[], StorageBackend | None] | None = None
    # Job routing: (kind, payload) -> (pool, priority).
    job_router: Callable[[str, dict[str, object]], tuple[str, int]] | None = None
    # Whether the one-click model should stay loaded with no editor open.
    keep_segmenter_loaded: Callable[[], bool] | None = None
    # Which optional features (e.g. "branches") a plugin has switched on.
    feature_check: Callable[[str], bool] = _no_features

    def add_router(self, router: APIRouter, **kwargs: Unpack[RouterOptions]) -> None:
        self.routers.append((router, kwargs))


registry = Registry()
_lock = threading.RLock()
_loading = False
_loaded = False


def feature_enabled(name: str) -> bool:
    return registry.feature_check(name)


def require_feature(name: str, label: str) -> None:
    """Refuse a request for an optional feature no installed plugin provides."""
    if not feature_enabled(name):
        raise AuthorizationFailed(f"{label}: not available on this server", feature=name)


def nav_items_for(is_admin: Callable[[], bool]) -> list[NavItem]:
    """Sidebar entries plugins added that this reader may see; asks who they are only if an entry depends on it."""
    return [
        item
        for item in registry.nav_items
        if (not item.feature or feature_enabled(item.feature)) and (not item.admin_only or is_admin())
    ]


def load_plugins(*, force: bool = False) -> Registry:
    """Discover and register plugins once per process."""
    global _loaded, _loading
    with _lock:
        # While loading, only this thread gets here: a plugin whose own code asks for the registry.
        if not _loading and (force or not _loaded):
            _loading = True
            try:
                _register_all()
                _loaded = True
            finally:
                _loading = False
    return registry


def _register_all() -> None:
    candidates: list[tuple[str, Callable[[Registry], None]]] = []
    for ep in entry_points(group="visiofirm.plugins"):
        try:
            candidates.append((ep.name, ep.load()))
        except Exception:  # a broken plugin must not stop the app
            logger.exception("Could not load plugin %s", ep.name)
    for spec in filter(None, (os.environ.get("VISIOFIRM_PLUGINS") or "").split(",")):
        module, _, attr = spec.strip().partition(":")
        try:
            candidates.append((module, resolve_name(f"{module}:{attr or 'register'}")))
        except Exception:
            logger.exception("Could not load plugin %s", spec)
    seen: set[str] = set()
    for name, register in candidates:
        if name in seen:
            continue
        seen.add(name)
        try:
            register(registry)
            registry.plugins.append(name)
            logger.info("Loaded plugin %s", name)
        except Exception:
            logger.exception("Plugin %s failed to register", name)
