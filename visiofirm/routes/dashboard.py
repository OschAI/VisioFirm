"""The projects a person may open, each with how far it has got."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from visiofirm import preferences
from visiofirm.accounts.access import Offers, open_project
from visiofirm.accounts.security import current_user_optional
from visiofirm.accounts.user import User
from visiofirm.api.deps import Jobs
from visiofirm.api.v1.media import media_url, thumbnail_url
from visiofirm.config import PROJECTS_FOLDER, VALID_VIDEO_EXTENSIONS
from visiofirm.db.organisations import Organisation, Role, get_organisation_store
from visiofirm.db.records import ImageFilter, ProjectInfo
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import VisioFirmError
from visiofirm.services.abilities import missing_for_scenes
from visiofirm.services.organisations import logo_url
from visiofirm.services.scenes.support import INSTALL_HINT
from visiofirm.storage import thumbnail_path
from visiofirm.templating import TEMPLATES

router = APIRouter()

RECENT_THUMBNAILS = 3


@dataclass(frozen=True, slots=True)
class Card:
    name: str
    title: str
    setup_type: str
    org: Organisation
    can_write: bool
    can_import: bool
    archived: bool
    images: list[str]
    videos: list[str]
    total: int
    annotated: int

    @property
    def percent(self) -> int:
        return round(100 * self.annotated / self.total) if self.total else 0


def _recent_videos(project: str) -> list[str]:
    """Newest few videos, for the project card."""
    folder = Path(PROJECTS_FOLDER) / project / "videos"
    if not folder.is_dir():
        return []
    files = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in VALID_VIDEO_EXTENSIONS]
    files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    return [media_url(project, folder.name, f.name) for f in files[:RECENT_THUMBNAILS]]


def _recent_images(repo: ProjectRepository, *, drawn: bool) -> list[str]:
    """The newest images' thumbnails; with ``drawn`` only those that are there already."""
    recent = repo.browser.page(ImageFilter(), order="-id", limit=RECENT_THUMBNAILS)
    return [
        thumbnail_url(repo.folder, Path(row.path).name, row.image_id)
        for row in recent
        if not drawn or thumbnail_path(repo, row.image_id).is_file()
    ]


def _seen(folder: str, info: ProjectInfo, user: User) -> tuple[list[str], list[str], int, int]:
    """Its newest images and videos, how many there are and how many are annotated.

    Both reads are bounded, whatever the size of the project.
    """
    try:
        repo = open_project(folder, user, write=False)
        videos = _recent_videos(folder) if info.setup_type.is_video else []
        # A scene's thumbnail is drawn by its background conversion, so a
        # card shown right after the import lists only those already drawn.
        images = [] if info.setup_type.is_video else _recent_images(repo, drawn=info.setup_type.is_scene)
        counts = repo.browser.counts()
        return images, videos, counts.total, counts.done
    except VisioFirmError:
        return [], [], 0, 0


def _card(
    folder: str, info: ProjectInfo, membership: tuple[Organisation, Role], archived: bool, user: User
) -> Card:
    org, role = membership
    images, videos, total, annotated = _seen(folder, info, user)
    offered = Offers(folder, user.id, role, archived)
    return Card(
        name=folder,
        title=info.name,
        setup_type=str(info.setup_type),
        org=org,
        can_write=offered.may("annotate"),
        can_import=offered.may("media"),
        archived=archived,
        images=images,
        videos=videos,
        total=total,
        annotated=annotated,
    )


@router.get("/dashboard/", response_class=HTMLResponse, name="dashboard")
def dashboard(
    request: Request,
    user: User | None = Depends(current_user_optional),
    archived: bool = Query(
        default=False, description="Show the archived projects instead of the active ones."
    ),
    workspace: str | None = Query(
        default=None,
        description="Switch to this workspace (its slug, or 'all') and remember it.",
    ),
) -> Response:
    """Project grid: the active projects, or with ``?archived=1`` the archived ones, in the chosen workspace."""
    if user is None:
        return RedirectResponse(url="/auth/login?next=/dashboard", status_code=status.HTTP_302_FOUND)

    # The grid shows what this account may open, not what is on disk, and each
    # card carries the role so the template can hide actions it cannot perform.
    store = get_organisation_store()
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
    return TEMPLATES.TemplateResponse(
        request,
        "dashboard.html",
        {
            "projects": [
                _card(folder, info, visible[folder], archived, user)
                for folder, info in ProjectRepository.catalogue()
                if folder in visible
            ],
            "user": user,
            "archived": archived,
            "archived_count": sum(r.archived for r in records),
            "workspace": current[0] if current else None,
            "role": str(current[1]) if current else None,
            "members": store.members(current[0].org_id) if current and not current[0].personal else [],
            "workspaces": len(memberships),
            "logos": {org.slug: logo_url(org) for org, _ in memberships.values()},
        },
    )


@router.get("/projects/new", response_class=HTMLResponse, name="new_project")
def new_project(request: Request, jobs: Jobs, user: User | None = Depends(current_user_optional)) -> Response:
    """The project types side by side, and the form that creates one."""
    if user is None:
        return RedirectResponse(url="/auth/login?next=/projects/new", status_code=status.HTTP_302_FOUND)
    # What to install for 3D scenes, when their extra is missing.
    scenes_hint = INSTALL_HINT if missing_for_scenes(jobs) else None
    return TEMPLATES.TemplateResponse(request, "project_new.html", {"user": user, "scenes_hint": scenes_hint})
