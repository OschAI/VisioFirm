"""The page a project's images or videos are annotated in."""

from __future__ import annotations

import os
from importlib.util import find_spec

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response

from visiofirm.accounts.access import may_take_out, offers, open_project
from visiofirm.accounts.security import get_current_user_from_cookie
from visiofirm.accounts.user import User
from visiofirm.annotypes import export_formats, get_type, listed_task
from visiofirm.annotypes.formats import FORMATS
from visiofirm.api.v1.media import media_url
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.schemas.classes import TaskOut
from visiofirm.services import annotation_sets, project_settings, sample_project, team, workflow
from visiofirm.services.annotation_tasks import list_tasks
from visiofirm.services.filter_operators import operators_by_field_type
from visiofirm.templating import TEMPLATES

router = APIRouter()


@router.get("/annotation/{project_name}", response_class=HTMLResponse, name="annotation")
def annotation(
    project_name: str,
    request: Request,
    user: User = Depends(get_current_user_from_cookie),
) -> Response:
    """Annotation workspace for one project."""
    repo = open_project(project_name, user, write=False)
    info = repo.project.info()
    accounts = get_organisation_store()
    record = accounts.project_record(repo.folder)
    # Several people annotate each image on their own only where several people work.
    shared = record is not None and not accounts.organisation(record.org_id).personal
    offered = offers(repo.folder, user.id)
    can_write = offered.may("annotate")
    context = {
        "project_name": repo.folder,
        "project_title": info.name,
        "setup_type": str(info.setup_type),
        "user": user,
        "annotation_style_config": info.annotation_style,
        "archived": offered.archived,
        "refusal": offered.why_not("annotate"),
        "can_write": can_write,
        "can_administer": offered.may("admin"),
        "can_configure": offered.may("settings"),
        "can_import": offered.may("media"),
        "can_decide": offered.may("review"),
        "can_export": may_take_out(repo.folder, user.id),
        "sample_project": sample_project.is_sample(repo),
        "media": info.setup_type.media,
    }
    tasks = list_tasks(repo)
    context |= _tasks_shown(repo, tasks)
    if info.setup_type.is_video:
        context |= _videos_shown(repo, tasks)
        return TEMPLATES.TemplateResponse(request, "video_annotation.html", context)
    context["can_finish"] = context["can_decide"] or not workflow.reviews_images(repo)
    context |= _images_shown(repo, user, tasks, shared=shared, writes=can_write)
    return TEMPLATES.TemplateResponse(request, "image_annotation.html", context)


def _tasks_shown(repo: ProjectRepository, tasks: list[TaskOut]) -> dict[str, object]:
    """The page renders the tools and options of every task the project has; the editor shows the active task's."""
    kinds = [get_type(task.type) for task in tasks]
    formats = [set(export_formats(kind, repo.setup_type.media)) for kind in kinds]
    return {
        "tasks": [task.model_dump(mode="json") for task in tasks],
        "task_types": {kind.key for kind in kinds},
        "object_tasks": any(kind.scope == "object" for kind in kinds),
        "item_tasks": any(kind.scope == "item" for kind in kinds),
        # The formats every task can be exported to, one folder each.
        "export_formats": set.intersection(*formats) if formats else set(),
        "own_formats": {row.key for row in FORMATS},
        "parquet": find_spec("pyarrow") is not None,
    }


def _videos_shown(repo: ProjectRepository, tasks: list[TaskOut]) -> dict[str, object]:
    listed = tasks[listed_task([task.type for task in tasks])]
    videos = [
        {
            "id": video.video_id,
            "filename": os.path.basename(video.path),
            # Media is addressed by folder, not by display name: "Highway Traffic"
            # lives in Highway_Traffic, and the two must not be confused.
            "url": media_url(repo.folder, "videos", os.path.basename(video.path)),
            "fps": video.fps,
            "frame_count": video.frame_count,
            "duration": video.duration,
            "width": video.width,
            "height": video.height,
        }
        for video in repo.videos.all()
    ]
    return {
        "videos": videos,
        "classes": listed.classes,
        "class_task": listed.key,
    }


def _images_shown(
    repo: ProjectRepository, user: User, tasks: list[TaskOut], *, shared: bool, writes: bool
) -> dict[str, object]:
    """Images are not listed here: the browser pages through them on
    demand, so a project of a million images costs what one of ten does."""
    kinds = [get_type(task.type) for task in tasks]
    team_work = shared and writes  # the team workflow, where several people share the work
    return {
        "classes": repo.classes.names(),
        "preannotation": project_settings.preannotation_defaults(repo),
        "annotation_sets": shared and annotation_sets.supported(repo.setup_type.media, kinds),
        "field_operators": operators_by_field_type(),
        "workflow": team_work,
        "can_review": team_work and team.can_review(repo, user.id),
        "skip_comment": team_work and workflow.settings(repo).skip_comment,
        "team": team.annotators(repo) if team_work else [],
    }
