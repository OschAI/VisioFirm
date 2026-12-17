"""Helpers every page template can call."""

from __future__ import annotations

from fastapi.templating import Jinja2Templates
from jinja2 import pass_context
from jinja2.runtime import Context

from visiofirm import admin, preferences
from visiofirm.db.accounts import Organisation, RecentProject, get_account_store
from visiofirm.models.user import User
from visiofirm.plugins import NavItem, nav_items_for
from visiofirm.schemas import Preferences, Shortcuts

SIDEBAR_PROJECTS = 5


@pass_context
def plugin_nav_items(context: Context) -> list[NavItem]:
    return nav_items_for(context.get("user") or context.get("current_user"))


def recent_projects(user: User) -> list[RecentProject]:
    """The newest projects in the side menu."""
    return get_account_store().recent_projects(user.id, SIDEBAR_PROJECTS)


def shared_organisations(user: User) -> list[Organisation]:
    """The organisations this account shares with other people; its personal workspace is left out."""
    return [org for org, _ in get_account_store().organisations_for(user.id) if not org.personal]


def is_admin(user: User) -> bool:
    return admin.is_admin(user.id)


def user_preferences(user: User) -> Preferences:
    """The display preferences, embedded in every page so the first frame already uses them."""
    return preferences.load(user.id)


def user_shortcuts(user: User) -> Shortcuts:
    """The editors' actions with this person's keys, for the pages that run or list them."""
    return preferences.get_shortcuts(user.id)


def install(templates: Jinja2Templates) -> None:
    templates.env.globals["plugin_nav_items"] = plugin_nav_items
    templates.env.globals["vf_recent_projects"] = recent_projects
    templates.env.globals["vf_shared_organisations"] = shared_organisations
    templates.env.globals["vf_is_admin"] = is_admin
    templates.env.globals["vf_preferences"] = user_preferences
    templates.env.globals["vf_shortcuts"] = user_shortcuts
