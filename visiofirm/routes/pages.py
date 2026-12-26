"""The pages of one project beside its editor, the settings, and the admin console."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from visiofirm.accounts.access import offers, open_project
from visiofirm.accounts.security import current_user_optional, get_current_user_from_cookie
from visiofirm.accounts.user import User
from visiofirm.errors import NotFound
from visiofirm.observability.incidents.places import where_from_request
from visiofirm.observability.incidents.recording import record_exception
from visiofirm.plugins import SettingsPanel, registry
from visiofirm.services import annotation_sets, project_settings
from visiofirm.templating import TEMPLATES

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/projects/{name}/analytics", response_class=HTMLResponse, name="project_analytics")
def project_analytics_page(
    name: str, request: Request, user: User = Depends(get_current_user_from_cookie)
) -> Response:
    """Per-person and per-day analytics for one project."""
    repo = open_project(name, user, write=False)
    info = repo.project.info()
    return TEMPLATES.TemplateResponse(
        request,
        "project_analytics.html",
        {"user": user, "project_name": repo.folder, "project_title": info.name},
    )


def _plugin_panels(request: Request, folder: str, user_id: int) -> list[SettingsPanel]:
    """The cards plugins add to this project's settings; in the place of one that fails, a card that says so."""
    shown: list[SettingsPanel] = []
    for number, offer in enumerate(registry.settings_panels):
        try:
            panel = offer(folder, user_id)
        except Exception as exc:  # the plugin's bug, not the page's
            logger.exception("A plugin's settings card failed")
            where = where_from_request(request, 200)
            incident = record_exception("server", exc, culprit="a plugin's settings card", where=where)
            said = (
                f"A plugin's card could not be shown. The administrator finds why under Incidents: {incident}"
            )
            panel = SettingsPanel(f"failed-{number}", "Plugin", said, icon="triangle-exclamation")
        if panel is not None:
            shown.append(panel)
    return shown


@router.get("/projects/{name}/settings", response_class=HTMLResponse, name="project_settings")
def project_settings_page(
    name: str, request: Request, user: User = Depends(get_current_user_from_cookie)
) -> Response:
    """One project's settings: general, classes, annotation layout, pre-annotation and the Danger Zone."""
    repo = open_project(name, user, write=False)
    settings = project_settings.read(repo, user.id)
    offered = offers(repo.folder, user.id)
    return TEMPLATES.TemplateResponse(
        request,
        "project_settings.html",
        {
            "user": user,
            "project_name": settings.project,
            "project_title": settings.name,
            "settings": settings.model_dump(mode="json"),
            "writer": offered.may("settings"),
            "administers": offered.may("admin"),
            "adds_classes": offered.may(None),
            "why_not_administer": offered.why_not("admin"),
            "several_passes": annotation_sets.supported_by(repo),
            "plugin_panels": _plugin_panels(request, repo.folder, user.id),
        },
    )


@router.get("/projects/{name}/runs", response_class=HTMLResponse, name="project_runs")
def project_runs_page(
    name: str, request: Request, user: User = Depends(get_current_user_from_cookie)
) -> Response:
    """Prediction runs, evaluation against the Final set and saved evaluations."""
    repo = open_project(name, user, write=False)
    offered = offers(repo.folder, user.id)
    info = repo.project.info()
    return TEMPLATES.TemplateResponse(
        request,
        "project_runs.html",
        {
            "user": user,
            "project_name": repo.folder,
            "project_title": info.name,
            "can_write": offered.may("annotate"),
            "archived": offered.archived,
        },
    )


# ---------------------------------------------------------------- settings
def _settings_page(request: Request, user: User, section: str, **context: object) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request, f"settings_{section}.html", {"user": user, "section": section, **context}
    )


@router.get("/settings", name="settings")
def settings_home() -> RedirectResponse:
    return RedirectResponse(url="/settings/preferences", status_code=status.HTTP_302_FOUND)


@router.get("/settings/preferences", response_class=HTMLResponse, name="preferences_settings")
def preferences_settings(request: Request, user: User = Depends(get_current_user_from_cookie)) -> Response:
    """How the editor draws, for this account."""
    return _settings_page(request, user, "preferences")


@router.get("/settings/shortcuts", response_class=HTMLResponse, name="shortcuts_settings")
def shortcuts_settings(request: Request, user: User = Depends(get_current_user_from_cookie)) -> Response:
    """The editors' keys, for this account."""
    return _settings_page(request, user, "shortcuts")


@router.get("/settings/account", response_class=HTMLResponse, name="account_settings")
def account_settings(request: Request, user: User = Depends(get_current_user_from_cookie)) -> Response:
    """Name, email and company."""
    return _settings_page(request, user, "account")


@router.get("/settings/organisations", response_class=HTMLResponse, name="organisation_settings")
def organisation_settings(request: Request, user: User = Depends(get_current_user_from_cookie)) -> Response:
    """The workspaces this account belongs to, and their members."""
    return _settings_page(request, user, "organisations")


@router.get("/settings/admin", name="admin_settings")
def admin_settings() -> RedirectResponse:
    """Install settings moved into the admin console; old links land on its agents section."""
    return RedirectResponse(url="/admin/agents", status_code=status.HTTP_301_MOVED_PERMANENTLY)


ADMIN_SECTIONS = (
    "overview",
    "usage",
    "users",
    "orgs",
    "projects",
    "access",
    "agents",
    "system",
    "incidents",
    "webhooks",
    "audit",
)


@router.get("/admin", response_class=HTMLResponse, name="admin_console")
@router.get("/admin/{section}", response_class=HTMLResponse, name="admin_section")
def admin_console(
    request: Request, section: str = "overview", user: User | None = Depends(current_user_optional)
) -> Response:
    """The admin console, for install administrators; anyone else gets a page saying why not."""
    from visiofirm.accounts.administrators import require_admin
    from visiofirm.config import get_settings
    from visiofirm.errors import AdminRequired
    from visiofirm.version import __version__

    if user is None:
        return RedirectResponse(url=f"/auth/login?next={request.url.path}", status_code=status.HTTP_302_FOUND)
    if section not in ADMIN_SECTIONS:
        raise NotFound("No such section of the admin console", section=section)
    try:
        require_admin(user.id)
    except AdminRequired as exc:
        return TEMPLATES.TemplateResponse(
            request,
            "admin_refused.html",
            {"user": user, "reason": exc.detail},
            status_code=status.HTTP_403_FORBIDDEN,
        )
    from visiofirm.db.incident_lists import open_count

    database = get_settings().database_kind
    return TEMPLATES.TemplateResponse(
        request,
        "admin_console.html",
        {
            "user": user,
            "section": section,
            "version": __version__,
            "database": database,
            "open_incidents": open_count(),
        },
    )


@router.get("/settings/assistant", response_class=HTMLResponse, name="assistant_settings")
def assistant_settings(request: Request, user: User = Depends(get_current_user_from_cookie)) -> Response:
    """LLM endpoints for the chat panel and MCP setup for external agents."""
    return TEMPLATES.TemplateResponse(
        request, "assistant_settings.html", {"user": user, "section": "assistant"}
    )


@router.get("/settings/security", response_class=HTMLResponse, name="security_settings")
def security_settings(request: Request, user: User = Depends(get_current_user_from_cookie)) -> Response:
    """Password, passkeys, two-step sign-in, sessions and access tokens."""
    return TEMPLATES.TemplateResponse(request, "security.html", {"user": user, "section": "security"})
