"""Projects: lifecycle, classes, display style, import and export."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, status
from fastapi.responses import FileResponse

from visiofirm.api.deps import (
    Accounts,
    CurrentUser,
    Projects,
    ReadableProject,
    project_root,
)
from visiofirm.api.v1.uploads import UploadArea
from visiofirm.config import get_settings
from visiofirm.db.accounts import Role
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import AuthorizationFailed, Conflict
from visiofirm.schemas import (
    AnnotationStyle,
    ClassesAdd,
    ClassesResult,
    ExportRequest,
    ImportRequest,
    ImportResult,
    ProjectCreate,
    ProjectDetail,
    ProjectStatisticsOut,
    ProjectSummary,
    Saved,
    SuggestedName,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects", tags=["projects"])


def _detail(repo: ProjectRepository, org: str, role: Role) -> ProjectDetail:
    info = repo.info()
    stats = repo.statistics()
    return ProjectDetail(
        name=info.name,
        description=info.description,
        setup_type=info.setup_type,
        created_at=info.created_at,
        image_count=stats.total_images,
        annotated_count=stats.annotated_images,
        classes=repo.classes(),
        annotation_style=info.annotation_style,
        org=org,
        role=str(role),
    )


def _unique_name(base: str = "VisioFirm") -> str:
    from visiofirm.db.accounts import get_account_store

    projects, store = get_settings().projects_dir, get_account_store()
    name, counter = base, 1
    while (projects / name).exists() or store.project_record(name) is not None:
        name, counter = f"{base}_{counter}", counter + 1
    return name


def _ingest(repo: ProjectRepository, upload_id: str, target_fps: float) -> ImportResult:
    """Move an upload's contents into a project and attach its annotations."""
    from visiofirm.config import VALID_IMAGE_EXTENSIONS, VALID_VIDEO_EXTENSIONS
    from visiofirm.domain import VideoRecord
    from visiofirm.services.importing import import_annotations, measure
    from visiofirm.utils.videoutils import get_video_metadata

    area = UploadArea.open(upload_id)
    repo.images_dir.mkdir(parents=True, exist_ok=True)

    images, videos = [], []
    for item in sorted(area.path.iterdir()):
        if not item.is_file() or item.name.startswith("."):
            continue
        suffix = item.suffix.lower()
        if suffix in {e.lower() for e in VALID_IMAGE_EXTENSIONS} and not repo.setup_type.is_video:
            target = repo.images_dir / item.name
            shutil.move(str(item), target)
            images.append(target)
        elif suffix in VALID_VIDEO_EXTENSIONS and repo.setup_type.is_video:
            repo.videos_dir.mkdir(parents=True, exist_ok=True)
            target = repo.videos_dir / item.name
            shutil.move(str(item), target)
            videos.append(target)

    new_images = repo.add_images(measure(images))

    new_videos = 0
    for path in videos:
        meta = get_video_metadata(str(path))
        if not meta:
            logger.warning("Could not read video metadata for %s", path.name)
            continue
        video_id = repo.add_video(
            VideoRecord(
                video_id=0,
                path=str(path.resolve()),
                name=path.name,
                duration=float(meta["duration"]),
                fps=float(meta["fps"]),
                frame_count=int(meta["frame_count"]),
                width=int(meta["width"]),
                height=int(meta["height"]),
            )
        )
        repo.register_frames(video_id, target_fps=target_fps)
        new_videos += 1

    annotated = import_annotations(repo, area.path)
    area.discard()
    return ImportResult(new_images=new_images, new_videos=new_videos, annotated_images=annotated)


@router.get("", response_model=list[ProjectSummary], summary="List projects")
async def list_projects(user: CurrentUser, accounts: Accounts) -> list[ProjectSummary]:
    """Every project in an organisation the signed-in account belongs to."""
    projects_dir = get_settings().projects_dir
    orgs = {org.org_id: (org, role) for org, role in accounts.organisations_for(user.id)}
    summaries = []
    for record in accounts.projects_visible_to(user.id):
        try:
            repo = ProjectRepository.open(projects_dir / record.name)
            info, stats = repo.info(), repo.statistics()
        except Exception:  # noqa: BLE001 - one broken project must not hide the rest
            logger.exception("Skipping unreadable project %s", record.name)
            continue
        org, role = orgs[record.org_id]
        summaries.append(
            ProjectSummary(
                name=info.name,
                setup_type=info.setup_type,
                created_at=info.created_at,
                image_count=stats.total_images,
                annotated_count=stats.annotated_images,
                org=org.slug,
                role=str(role),
            )
        )
    return summaries


@router.get("/suggest-name", response_model=SuggestedName, summary="A project name that is still free")
async def suggest_name(user: CurrentUser) -> SuggestedName:
    return SuggestedName(name=_unique_name())


@router.post(
    "", response_model=ProjectDetail, status_code=status.HTTP_201_CREATED, summary="Create a project"
)
async def create_project(body: ProjectCreate, user: CurrentUser, accounts: Accounts) -> ProjectDetail:
    if body.org:
        org = accounts.organisation_by_slug(body.org)
        role = accounts.role_in(org.org_id, user.id)
        if role is None or not role.can_write:
            raise AuthorizationFailed("You cannot create projects here", org=body.org)
    else:
        org, role = accounts.personal_organisation(user.id, user.username), Role.OWNER

    name = body.name or _unique_name()
    root = project_root(name)
    # Both halves are checked: a folder can outlive its row after a failed
    # delete, and a row can outlive its folder if someone removes it by hand.
    if root.exists() or accounts.project_record(root.name) is not None:
        raise Conflict("A project with that name already exists", project=name)

    # Both halves are undone on failure. Removing only the folder left the
    # row behind, and the duplicate check above then refused the name for
    # good -- a project whose import failed could never be created again.
    repo = ProjectRepository.create(
        root,
        name=name,
        setup_type=body.setup_type,
        description=body.description,
        org_id=org.org_id,
        created_by=user.id,
    )
    try:
        repo.add_classes(body.classes)
        repo.images_dir.mkdir(parents=True, exist_ok=True)
        if body.setup_type.is_video:
            repo.videos_dir.mkdir(parents=True, exist_ok=True)
        if body.upload_id:
            _ingest(repo, body.upload_id, body.target_fps)
    except Exception:
        repo.delete()
        shutil.rmtree(root, ignore_errors=True)
        raise
    return _detail(repo, org.slug, role)


@router.get("/{name}", response_model=ProjectDetail, summary="Project detail")
async def get_project_detail(
    name: str, user: CurrentUser, repo: Projects, accounts: Accounts
) -> ProjectDetail:
    record = accounts.authorise(project_root(name).name, user.id)
    org = accounts.organisation(record.org_id)
    return _detail(repo, org.slug, accounts.role_in(record.org_id, user.id))


@router.delete("/{name}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a project")
async def delete_project(name: str, user: CurrentUser, accounts: Accounts) -> None:
    root = project_root(name)
    record = accounts.authorise(root.name, user.id, write=True)
    role = accounts.role_in(record.org_id, user.id)
    if not role.can_administer:
        raise AuthorizationFailed("Only an owner can delete a project", role=str(role))
    ProjectRepository.open(root).delete()
    shutil.rmtree(root, ignore_errors=True)
    if root.exists():
        raise Conflict("Project folder is still in use", project=name)


@router.get(
    "/{name}/statistics", response_model=ProjectStatisticsOut, summary="Annotation progress and class balance"
)
async def project_statistics(name: str, user: CurrentUser, repo: Projects) -> ProjectStatisticsOut:
    stats = repo.statistics()
    return ProjectStatisticsOut(
        total_images=stats.total_images,
        annotated_images=stats.annotated_images,
        non_annotated_images=stats.non_annotated_images,
        reviewed_images=stats.reviewed_images,
        class_distribution=stats.class_distribution,
        annotations_per_image=stats.annotations_per_image,
    )


@router.get("/{name}/classes", response_model=list[str], summary="List classes")
async def list_classes(name: str, user: CurrentUser, repo: Projects) -> list[str]:
    return repo.classes()


@router.post("/{name}/classes", response_model=ClassesResult, summary="Add classes")
async def add_classes(name: str, body: ClassesAdd, user: CurrentUser, repo: Projects) -> ClassesResult:
    return ClassesResult(added=repo.add_classes(body.classes), classes=repo.classes())


@router.put("/{name}/style", response_model=Saved, summary="Save annotation display style")
async def set_style(name: str, body: AnnotationStyle, user: CurrentUser, repo: Projects) -> Saved:
    repo.set_annotation_style(body.style.model_dump(exclude_none=True))
    return Saved()


@router.post("/{name}/imports", response_model=ImportResult, summary="Import an upload")
async def import_upload(name: str, body: ImportRequest, user: CurrentUser, repo: Projects) -> ImportResult:
    """Add an upload's images, videos and annotations to an existing project."""
    return _ingest(repo, body.upload_id, body.target_fps)


@router.post("/{name}/exports", summary="Export annotations")
def export_project(
    name: str,
    body: ExportRequest,
    user: CurrentUser,
    repo: ReadableProject,
    background: BackgroundTasks,
) -> FileResponse:
    """Build the dataset archive and stream it back.

    Declared `def`, not `async def`: building the archive is seconds of CPU
    and disk, and Starlette runs a sync handler in its threadpool rather than
    stalling the event loop for everyone else.
    """
    from visiofirm.exporter import VFExporter

    settings = get_settings()
    settings.tmp_dir.mkdir(parents=True, exist_ok=True)
    exporter = VFExporter(
        project=repo,
        path=str(settings.tmp_dir),
        format=body.format,
        selected_images=body.images or None,
        split_choices=body.split_choices,
        split_ratios=body.split_ratios,
        videos=body.videos or None,
        extract_frames=body.extract_frames,
        semantic=body.semantic,
    )
    archive = Path(exporter.export())
    background.add_task(archive.unlink, missing_ok=True)
    return FileResponse(archive, media_type="application/zip", filename=archive.name)
