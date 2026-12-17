"""Server-rendered pages.

Everything the browser does afterwards goes through ``/api/v1``; these three
routes exist only to deliver the initial HTML. The JSON endpoints that used to
live alongside them moved into the versioned API, which is why this file
replaces ``annotation.py``, ``dashboard.py`` and ``importer.py``.
"""

from __future__ import annotations

import logging
import os
from importlib.util import find_spec
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from visiofirm import preferences
from visiofirm.annotypes import export_formats, get_type, listed_task
from visiofirm.api.deps import open_project
from visiofirm.api.v1.media import media_url, thumbnail_url
from visiofirm.api.v1.orgs import logo_url
from visiofirm.config import PROJECTS_FOLDER, VALID_VIDEO_EXTENSIONS
from visiofirm.db.accounts import get_account_store
from visiofirm.db.repository import ImageFilter
from visiofirm.domain import SetupType
from visiofirm.errors import AuthenticationFailed, NotFound, VisioFirmError
from visiofirm.models.user import User
from visiofirm.security import get_current_user_from_cookie
from visiofirm.services import annotation_sets, project_settings, workflow
from visiofirm.services.annotation_tasks import list_tasks
from visiofirm.services.scenes import INSTALL_HINT, missing_modules
from visiofirm.storage import thumbnail_path
from visiofirm.templating import install as install_template_globals

logger = logging.getLogger(__name__)

router = APIRouter()
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))
install_template_globals(templates)

RECENT_THUMBNAILS = 3


async def current_user_optional(request: Request) -> User | None:
    """The signed-in account, or ``None`` -- never an error.

    The pages that use this choose between a redirect and a dashboard, so a
    missing cookie is an answer rather than a failure.
    """
    try:
        return await get_current_user_from_cookie(request)
    except AuthenticationFailed:
        return None


def _recent_videos(project: str) -> list[str]:
    """Newest few videos, for the project card."""
    folder = Path(PROJECTS_FOLDER) / project / "videos"
    if not folder.is_dir():
        return []
    files = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in VALID_VIDEO_EXTENSIONS]
    files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    return [media_url(project, folder.name, f.name) for f in files[:RECENT_THUMBNAILS]]


@router.get("/dashboard/", response_class=HTMLResponse, name="dashboard")
async def dashboard(
    request: Request,
    user: User | None = Depends(current_user_optional),
    archived: bool = Query(
        default=False, description="Show the archived projects instead of the active ones."
    ),
    workspace: str | None = Query(
        default=None,
        description="Switch to this workspace (an organisation's slug, or 'all') and remember it.",
    ),
):
    """Project grid: the active projects, or with ``?archived=1`` the archived ones, in the chosen workspace."""
    if user is None:
        return RedirectResponse(url="/auth/login?next=/dashboard", status_code=status.HTTP_302_FOUND)

    from visiofirm.projects import VFProjects

    # The grid shows what this account may open, not what is on disk, and each
    # card carries the role so the template can hide actions it cannot perform.
    store = get_account_store()
    store.personal_organisation(user.id, user.username)
    memberships = {org.org_id: (org, role) for org, role in store.organisations_for(user.id)}
    if workspace is not None:
        preferences.update_preferences(user.id, {"workspace": None if workspace == "all" else workspace})
    chosen = preferences.load(user.id).workspace
    current = next(((org, role) for org, role in memberships.values() if org.slug == chosen), None)
    records = [
        r for r in store.projects_visible_to(user.id) if current is None or r.org_id == current[0].org_id
    ]
    visible = {r.name: memberships[r.org_id] for r in records if r.archived == archived}
    archived_count = sum(r.archived for r in records)

    projects = []
    for entry in VFProjects.list(PROJECTS_FOLDER):
        membership = visible.get(entry["name"])
        if membership is None:
            continue
        org, role = membership
        is_video = "Video" in entry.get("setup_type", "")
        entry["org"] = org
        entry["can_write"] = role.can_write
        entry["archived"] = archived
        entry["videos"], entry["images"] = [], []
        entry["total"] = entry["annotated"] = entry["percent"] = 0

        # The card says what the project is and how far it has got. Both
        # reads are bounded, whatever the size of the project.
        try:
            repo = open_project(entry["name"], user, write=False)
            if is_video:
                entry["videos"] = _recent_videos(entry["name"])
            else:
                recent = repo.image_page(ImageFilter(), order="-id", limit=RECENT_THUMBNAILS)
                # A scene's thumbnail is drawn by its background conversion, so a
                # card shown right after the import lists only those already drawn.
                if entry.get("setup_type") == SetupType.SCENE_3D:
                    recent = [r for r in recent if thumbnail_path(repo, r.image_id).is_file()]
                entry["images"] = [thumbnail_url(repo.folder, Path(r.path).name, r.image_id) for r in recent]
            counts = repo.image_counts()
            entry["total"] = counts.total
            entry["annotated"] = counts.done
            entry["percent"] = round(100 * counts.done / counts.total) if counts.total else 0
        except VisioFirmError:
            pass
        projects.append(entry)
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "projects": projects,
            "user": user,
            "archived": archived,
            "archived_count": archived_count,
            "workspace": current[0] if current else None,
            "role": str(current[1]) if current else None,
            "members": store.members(current[0].org_id) if current and not current[0].personal else [],
            "workspaces": len(memberships),
            "logos": {org.slug: logo_url(org) for org, _ in memberships.values()},
        },
    )


@router.get("/projects/new", response_class=HTMLResponse, name="new_project")
async def new_project(request: Request, user: User | None = Depends(current_user_optional)):
    """The project types side by side, and the form that creates one."""
    if user is None:
        return RedirectResponse(url="/auth/login?next=/projects/new", status_code=status.HTTP_302_FOUND)
    # What to install for 3D scenes, when their extra is missing.
    scenes_hint = INSTALL_HINT if missing_modules() else None
    return templates.TemplateResponse(request, "project_new.html", {"user": user, "scenes_hint": scenes_hint})


@router.get("/annotation/{project_name}", response_class=HTMLResponse, name="annotation")
async def annotation(
    project_name: str,
    request: Request,
    user: User = Depends(get_current_user_from_cookie),
):
    """Annotation workspace for one project."""
    try:
        repo = open_project(project_name, user, write=False)
        info = repo.info()
        # Media is addressed by folder, not by display name: "Highway Traffic"
        # lives in Highway_Traffic, and the two must not be confused.
        folder = repo.folder
        accounts = get_account_store()
        record = accounts.project_record(folder)
        archived = record is not None and record.archived
        # Several people annotate each image on their own only where several people work.
        shared = record is not None and not accounts.organisation(record.org_id).personal
        role = accounts.role_in(record.org_id, user.id) if record is not None else None
        can_write = role is not None and role.can_write and not archived
        team_work = shared and can_write
        # The page renders the tools and options of every task the project has;
        # the editor shows the active task's.
        tasks = list_tasks(repo)
        kinds = [get_type(task.type) for task in tasks]
        media = info.setup_type.media
        task_context = {
            "media": media,
            "tasks": [task.model_dump(mode="json") for task in tasks],
            "task_types": {kind.key for kind in kinds},
            "object_tasks": any(kind.scope == "object" for kind in kinds),
            "item_tasks": any(kind.scope == "item" for kind in kinds),
            # The formats every task can be exported to, one folder each.
            "export_formats": set.intersection(*(set(export_formats(kind, media)) for kind in kinds))
            if kinds
            else set(),
            "parquet": find_spec("pyarrow") is not None,
        }

        if info.setup_type.is_video:
            videos = [
                {
                    "id": video.video_id,
                    "filename": os.path.basename(video.path),
                    "url": media_url(folder, "videos", os.path.basename(video.path)),
                    "fps": video.fps,
                    "frame_count": video.frame_count,
                    "duration": video.duration,
                    "width": video.width,
                    "height": video.height,
                }
                for video in repo.videos()
            ]
            listed = tasks[listed_task([task.type for task in tasks])]
            return templates.TemplateResponse(
                request,
                "video_annotation.html",
                {
                    "project_name": project_name,
                    "videos": videos,
                    "classes": listed.classes,
                    "class_task": listed.key,
                    "setup_type": str(info.setup_type),
                    "image_annotators": {},
                    "user": user,
                    "current_user_avatar": user.avatar,
                    "annotation_style_config": info.annotation_style,
                    "archived": archived,
                    "can_write": can_write,
                    **task_context,
                },
            )

        # Images are not listed here: the browser pages through them on
        # demand, so a project of a million images costs what one of ten does.
        return templates.TemplateResponse(
            request,
            "image_annotation.html",
            {
                "project_name": project_name,
                "classes": repo.classes(),
                "annotation_style_config": info.annotation_style,
                "setup_type": str(info.setup_type),
                "user": user,
                "archived": archived,
                "preannotation": project_settings.preannotation_defaults(repo),
                "annotation_sets": shared and annotation_sets.supported(media, kinds),
                **task_context,
                "can_write": can_write,
                # The team workflow, where several people share the work.
                "workflow": team_work,
                "can_review": team_work and workflow.can_review(repo, user.id),
                "skip_comment": team_work and workflow.settings(repo).skip_comment,
                "team": workflow.team(repo) if team_work else [],
            },
        )
    except VisioFirmError:
        raise
    except Exception:
        logger.exception("Could not render the annotation view for %s", project_name)
        raise


@router.get("/projects/{name}/analytics", response_class=HTMLResponse, name="project_analytics")
async def project_analytics_page(
    name: str, request: Request, user: User = Depends(get_current_user_from_cookie)
):
    """Per-person and per-day analytics for one project."""
    repo = open_project(name, user, write=False)
    info = repo.info()
    return templates.TemplateResponse(
        request,
        "project_analytics.html",
        {"user": user, "project_name": repo.folder, "project_title": info.name},
    )


@router.get("/projects/{name}/settings", response_class=HTMLResponse, name="project_settings")
async def project_settings_page(
    name: str, request: Request, user: User = Depends(get_current_user_from_cookie)
):
    """One project's settings: general, classes, annotation layout, pre-annotation and the Danger Zone."""
    repo = open_project(name, user, write=False)
    settings = project_settings.read(repo, user.id)
    return templates.TemplateResponse(
        request,
        "project_settings.html",
        {
            "user": user,
            "project_name": settings.project,
            "settings": settings.model_dump(mode="json"),
            "several_passes": annotation_sets.supported_by(repo),
        },
    )


@router.get("/projects/{name}/runs", response_class=HTMLResponse, name="project_runs")
async def project_runs_page(name: str, request: Request, user: User = Depends(get_current_user_from_cookie)):
    """Prediction runs, evaluation against the Final set and saved evaluations."""
    repo = open_project(name, user, write=False)
    accounts = get_account_store()
    record = accounts.project_record(repo.folder)
    role = accounts.role_in(record.org_id, user.id) if record is not None else None
    archived = record is not None and record.archived
    info = repo.info()
    return templates.TemplateResponse(
        request,
        "project_runs.html",
        {
            "user": user,
            "project_name": repo.folder,
            "project_title": info.name,
            "can_write": role is not None and role.can_write and not archived,
            "archived": archived,
        },
    )


# ---------------------------------------------------------------- settings
def _settings_page(request: Request, user: User, section: str, **context: object) -> HTMLResponse:
    return templates.TemplateResponse(
        request, f"settings_{section}.html", {"user": user, "section": section, **context}
    )


@router.get("/settings", name="settings")
async def settings_home() -> RedirectResponse:
    return RedirectResponse(url="/settings/preferences", status_code=status.HTTP_302_FOUND)


@router.get("/settings/preferences", response_class=HTMLResponse, name="preferences_settings")
async def preferences_settings(request: Request, user: User = Depends(get_current_user_from_cookie)):
    """How the editor draws, for this account."""
    return _settings_page(request, user, "preferences")


@router.get("/settings/shortcuts", response_class=HTMLResponse, name="shortcuts_settings")
async def shortcuts_settings(request: Request, user: User = Depends(get_current_user_from_cookie)):
    """The editors' keys, for this account."""
    return _settings_page(request, user, "shortcuts")


@router.get("/settings/account", response_class=HTMLResponse, name="account_settings")
async def account_settings(request: Request, user: User = Depends(get_current_user_from_cookie)):
    """Name, email and company."""
    return _settings_page(request, user, "account")


@router.get("/settings/organisations", response_class=HTMLResponse, name="organisation_settings")
async def organisation_settings(request: Request, user: User = Depends(get_current_user_from_cookie)):
    """The organisations this account belongs to, and their members."""
    return _settings_page(request, user, "organisations")


@router.get("/settings/admin", name="admin_settings")
async def admin_settings() -> RedirectResponse:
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
async def admin_console(
    request: Request, section: str = "overview", user: User | None = Depends(current_user_optional)
):
    """The admin console, for install administrators; anyone else gets a page saying why not."""
    from visiofirm import __version__
    from visiofirm.admin import require_admin
    from visiofirm.config import get_settings
    from visiofirm.errors import AdminRequired

    if user is None:
        return RedirectResponse(url=f"/auth/login?next={request.url.path}", status_code=status.HTTP_302_FOUND)
    if section not in ADMIN_SECTIONS:
        raise NotFound("No such section of the admin console", section=section)
    try:
        require_admin(user.id)
    except AdminRequired as exc:
        return templates.TemplateResponse(
            request,
            "admin_refused.html",
            {"user": user, "reason": exc.detail},
            status_code=status.HTTP_403_FORBIDDEN,
        )
    from visiofirm.observability.incidents import open_count

    database = get_settings().database_kind
    return templates.TemplateResponse(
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
async def assistant_settings(request: Request, user: User = Depends(get_current_user_from_cookie)):
    """LLM endpoints for the chat panel and MCP setup for external agents."""
    return templates.TemplateResponse(
        request, "assistant_settings.html", {"user": user, "section": "assistant"}
    )


@router.get("/settings/security", response_class=HTMLResponse, name="security_settings")
async def security_settings(request: Request, user: User = Depends(get_current_user_from_cookie)):
    """Password, passkeys, two-step sign-in, sessions and access tokens."""
    return templates.TemplateResponse(request, "security.html", {"user": user, "section": "security"})
