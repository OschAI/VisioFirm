"""Helpers every page template can call."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi.templating import Jinja2Templates
from jinja2 import pass_context
from jinja2.runtime import Context

from visiofirm import assets, preferences
from visiofirm.accounts import administrators
from visiofirm.accounts.user import User
from visiofirm.db.organisations import Organisation, RecentProject, get_organisation_store
from visiofirm.plugins import NavItem, nav_items_for
from visiofirm.schemas.account import Preferences
from visiofirm.schemas.security import LEAST_PASSWORD
from visiofirm.schemas.shortcuts import Shortcuts
from visiofirm.version import __version__

SIDEBAR_PROJECTS = 5


@pass_context
def plugin_nav_items(context: Context) -> list[NavItem]:
    user = context.get("user") or context.get("current_user")
    return nav_items_for(lambda: user is not None and is_admin(user))


def recent_projects(user: User) -> list[RecentProject]:
    """The newest projects in the side menu."""
    return get_organisation_store().recent_projects(user.id, SIDEBAR_PROJECTS)


def shared_organisations(user: User) -> list[Organisation]:
    """The organisations this account shares with other people; its personal workspace is left out."""
    return [org for org, _ in get_organisation_store().organisations_for(user.id) if not org.personal]


def is_admin(user: User) -> bool:
    return administrators.is_admin(user.id)


def user_preferences(user: User) -> Preferences:
    """The display preferences, embedded in every page so the first frame already uses them."""
    return preferences.load(user.id)


def user_shortcuts(user: User) -> Shortcuts:
    """The editors' actions with this person's keys, for the pages that run or list them."""
    return preferences.get_shortcuts(user.id)


def segment(name: str) -> str:
    """A name as one part of an address, as ``segment()`` in core/api/paths.ts: "." and ".." lead elsewhere."""
    if name in ("", ".", ".."):
        raise ValueError(f"{name!r} cannot be part of an address")
    return quote(name, safe="")


def install(templates: Jinja2Templates) -> None:
    manifest = assets.Manifest(assets.DIST)
    templates.env.filters["segment"] = segment
    templates.env.globals["script"] = manifest.script
    templates.env.globals["style"] = manifest.style
    templates.env.globals["vf_version"] = __version__
    templates.env.globals["least_password"] = LEAST_PASSWORD
    templates.env.globals["plugin_nav_items"] = plugin_nav_items
    templates.env.globals["vf_recent_projects"] = recent_projects
    templates.env.globals["vf_shared_organisations"] = shared_organisations
    templates.env.globals["vf_is_admin"] = is_admin
    templates.env.globals["vf_preferences"] = user_preferences
    templates.env.globals["vf_shortcuts"] = user_shortcuts


# The pages' own; a plugin installs the helpers into its own.
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
install(TEMPLATES)
