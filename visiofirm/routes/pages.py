"""Server-rendered pages.

Everything the browser does afterwards goes through ``/api/v1``; these three
routes exist only to deliver the initial HTML. The JSON endpoints that used to
live alongside them moved into the versioned API, which is why this file
replaces ``annotation.py``, ``dashboard.py`` and ``importer.py``.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from visiofirm.api.deps import open_project
from visiofirm.api.v1.media import media_url
from visiofirm.config import PROJECTS_FOLDER, VALID_IMAGE_EXTENSIONS, VALID_VIDEO_EXTENSIONS
from visiofirm.db.accounts import get_account_store
from visiofirm.errors import AuthenticationFailed, VisioFirmError
from visiofirm.models.user import User, user_initials
from visiofirm.security import get_current_user_from_cookie

logger = logging.getLogger(__name__)

router = APIRouter()
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))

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


def _recent_media(project: str, is_video: bool) -> list[str]:
    """Newest few files, for the project card's thumbnails."""
    folder = Path(PROJECTS_FOLDER) / project / ("videos" if is_video else "images")
    if not folder.is_dir():
        return []
    extensions = VALID_VIDEO_EXTENSIONS if is_video else VALID_IMAGE_EXTENSIONS
    files = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in extensions]
    files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    return [media_url(project, folder.name, f.name) for f in files[:RECENT_THUMBNAILS]]


@router.get("/dashboard/", response_class=HTMLResponse, name="dashboard")
async def dashboard(request: Request, user: User | None = Depends(current_user_optional)):
    """Project grid."""
    if user is None:
        return RedirectResponse(url="/auth/login?next=/dashboard", status_code=status.HTTP_302_FOUND)

    from visiofirm.projects import VFProjects

    # The grid shows what this account may open, not what is on disk, and each
    # card carries the role so the template can hide actions it cannot perform.
    store = get_account_store()
    memberships = {org.org_id: (org, role) for org, role in store.organisations_for(user.id)}
    visible = {r.name: memberships[r.org_id] for r in store.projects_visible_to(user.id)}

    projects = []
    for entry in VFProjects.list(PROJECTS_FOLDER):
        membership = visible.get(entry["name"])
        if membership is None:
            continue
        org, role = membership
        is_video = "Video" in entry.get("setup_type", "")
        entry["videos" if is_video else "images"] = _recent_media(entry["name"], is_video)
        entry["org"] = None if org.personal else org.name
        entry["can_write"] = role.can_write
        entry["can_delete"] = role.can_administer

        # The card says what the project is and how far it has got; before,
        # it was a title and a strip of thumbnails with no other information.
        try:
            stats = open_project(entry["name"], user, write=False).statistics()
            entry["total"] = stats.total_images
            entry["annotated"] = stats.annotated_images
            entry["percent"] = (
                round(100 * stats.annotated_images / stats.total_images) if stats.total_images else 0
            )
        except VisioFirmError:
            entry["total"] = entry["annotated"] = entry["percent"] = 0
        projects.append(entry)
    return templates.TemplateResponse(request, "dashboard.html", {"projects": projects, "user": user})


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

        if info.setup_type.is_video:
            videos = [
                {
                    "id": video.video_id,
                    "filename": os.path.basename(video.path),
                    "url": media_url(folder, "videos", os.path.basename(video.path)),
                    "date": "",
                    "annotated": False,
                    "preannotated": False,
                }
                for video in repo.videos()
            ]
            return templates.TemplateResponse(
                request,
                "video_annotation.html",
                {
                    "project_name": project_name,
                    "videos": videos,
                    "classes": repo.classes(),
                    "setup_type": str(info.setup_type),
                    "image_annotators": {},
                    "user": user,
                    "current_user_avatar": user.avatar,
                },
            )

        sizes = {image.image_id: image for image in repo.images()}
        images, annotators = [], {}
        for s in repo.image_statuses():
            if s.image_id not in sizes:
                continue
            filename = os.path.basename(s.path)
            url = media_url(folder, "images", filename)
            images.append(
                {
                    "id": s.image_id,
                    "filename": filename,
                    "url": url,
                    "date": "",
                    "annotated": s.annotated or s.reviewed,
                    "preannotated": s.predicted and not s.annotated and not s.reviewed,
                }
            )
            annotators[url] = user_initials(s.reviewer_id)

        return templates.TemplateResponse(
            request,
            "image_annotation.html",
            {
                "project_name": project_name,
                "images": images,
                "classes": repo.classes(),
                "annotation_style_config": info.annotation_style,
                "setup_type": str(info.setup_type),
                "image_annotators": annotators,
                "user": user,
                "current_user_avatar": user.avatar,
            },
        )
    except VisioFirmError:
        raise
    except Exception:
        logger.exception("Could not render the annotation view for %s", project_name)
        raise
