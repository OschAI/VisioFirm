"""Extension points, and the loader that fills them from installed plugins.

A plugin is a callable registered under the ``visiofirm.plugins`` entry-point
group (or named in ``VISIOFIRM_PLUGINS`` as ``module:function``). It receives
the :data:`registry` and adds to whichever hooks it needs. Core code calls
the hooks and never imports a plugin, so every hook has a no-op default.
"""

from __future__ import annotations

import importlib
import logging
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:  # pragma: no cover
    from argparse import _SubParsersAction

    from fastapi import APIRouter, FastAPI, Request

    from visiofirm.actor import Actor
    from visiofirm.agent.tools import Tool, ToolContext
    from visiofirm.models.user import User

logger = logging.getLogger(__name__)

# (token, request) -> (user, actor) when the plugin recognises the token.
Authenticator = Callable[[str, "Request"], "tuple[User, Actor] | None"]
# (folder, user_id, write, action) -> True allow, False deny, None no opinion.
ProjectAuthorizer = Callable[[str, int, bool, str | None], "bool | None"]


class StorageBackend(Protocol):
    """Object storage that keeps media; local paths are its cache. See :mod:`visiofirm.storage`."""

    def fetch(self, path: str) -> None: ...
    def upload(self, path: str) -> None: ...
    def delete(self, path: str) -> None: ...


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


@dataclass(slots=True)
class Registry:
    plugins: list[str] = field(default_factory=list)
    routers: list[tuple[APIRouter, dict[str, Any]]] = field(default_factory=list)
    app_setup: list[Callable[[FastAPI], None]] = field(default_factory=list)
    startup: list[Callable[[FastAPI], None]] = field(default_factory=list)
    shutdown: list[Callable[[FastAPI], None]] = field(default_factory=list)
    authenticators: list[Authenticator] = field(default_factory=list)
    # (user, actor) -> None, or raise AuthenticationFailed: deprovisioned
    # accounts (SCIM), IP allow-lists. Runs on every authenticated request.
    account_checks: list[Callable[[User, Actor], None]] = field(default_factory=list)
    project_authorizers: list[ProjectAuthorizer] = field(default_factory=list)
    login_providers: list[Callable[[], list[LoginProvider]]] = field(default_factory=list)
    nav_items: list[NavItem] = field(default_factory=list)
    # Called per request so org-defined tools appear.
    tool_providers: list[Callable[[ToolContext | None], list[Tool]]] = field(default_factory=list)
    # Agent policy: (context, tool name) -> "allow" | "deny" | "approve" | None
    tool_policies: list[Callable[[ToolContext, str], str | None]] = field(default_factory=list)
    # LLM gateway: (context) -> list of provider dicts the user may pick from.
    provider_sources: list[Callable[[ToolContext], list[dict[str, Any]]]] = field(default_factory=list)
    # Before an LLM call: (context, provider dict) -> raise to refuse.
    llm_guards: list[Callable[[ToolContext, dict[str, Any]], None]] = field(default_factory=list)
    # Each adds subcommands to the ``visiofirm`` CLI's subparsers.
    cli_commands: list[Callable[[_SubParsersAction], None]] = field(default_factory=list)
    # A media storage backend replacing local-only storage.
    storage: StorageBackend | None = None
    # Job routing: (kind, payload) -> (pool, priority).
    job_router: Callable[[str, dict[str, Any]], tuple[str, int]] | None = None
    # Whether the one-click model should stay loaded with no editor open.
    keep_segmenter_loaded: Callable[[], bool] | None = None
    # Which optional features (e.g. "branches") a plugin has switched on.
    feature_check: Callable[[str], bool] = _no_features

    def add_router(self, router: APIRouter, **kwargs: Any) -> None:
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
        from visiofirm.errors import AuthorizationFailed

        raise AuthorizationFailed(f"{label}: not available on this server", feature=name)


def nav_items_for(user: User | None = None) -> list[NavItem]:
    """Sidebar entries plugins added that this user may see."""
    out = []
    for item in registry.nav_items:
        if item.feature and not feature_enabled(item.feature):
            continue
        if item.admin_only:
            from visiofirm.admin import is_admin

            if user is None or not is_admin(user.id):
                continue
        out.append(item)
    return out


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
        except Exception:  # noqa: BLE001 - a broken plugin must not stop the app
            logger.exception("Could not load plugin %s", ep.name)
    for spec in filter(None, (os.environ.get("VISIOFIRM_PLUGINS") or "").split(",")):
        module, _, attr = spec.strip().partition(":")
        try:
            candidates.append((module, getattr(importlib.import_module(module), attr or "register")))
        except Exception:  # noqa: BLE001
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
        except Exception:  # noqa: BLE001
            logger.exception("Plugin %s failed to register", name)
