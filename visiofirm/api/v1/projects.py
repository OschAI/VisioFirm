"""Projects: lifecycle, classes, display style, import and export."""

from __future__ import annotations

import json
import logging
import shutil
import tarfile
import zipfile
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, status
from fastapi.responses import FileResponse
from pydantic import JsonValue

from visiofirm.actor import require_every_project, require_scope
from visiofirm.api.deps import (
    Accounts,
    CurrentUser,
    Jobs,
    Projects,
    ReadableProject,
    ReadableTaskProject,
    TaskProject,
    authorise_project,
    open_project,
    project_root,
)
from visiofirm.api.v1.uploads import UploadArea
from visiofirm.config import (
    VALID_IMAGE_EXTENSIONS,
    VALID_SCENE_EXTENSIONS,
    VALID_VIDEO_EXTENSIONS,
    get_settings,
)
from visiofirm.db.accounts import Role, get_account_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import AnnotationKind, SetupType, UpAxis, VideoRecord
from visiofirm.errors import AuthorizationFailed, Conflict, ValidationFailed
from visiofirm.fields import json_fault
from visiofirm.models.user import User
from visiofirm.schemas import (
    AnnotationStyle,
    ClassBalance,
    ClassesAdd,
    ClassesOrder,
    ClassesResult,
    ExportRequest,
    ImportRequest,
    ImportResult,
    ProjectCreate,
    ProjectDetail,
    ProjectOwner,
    ProjectSettings,
    ProjectSettingsUpdate,
    ProjectStatisticsOut,
    ProjectSummary,
    ProjectTransfer,
    RejectedFile,
    Saved,
    SuggestedName,
    VisibilityChange,
)
from visiofirm.services import annotation_tasks, kept_exports, project_settings, scenes, versioning
from visiofirm.services.class_balance import class_balance as compute_balance
from visiofirm.services.class_policy import check_class_change
from visiofirm.services.jobs import JobBackend

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects", tags=["projects"])


def _detail(repo: ProjectRepository, org: str, role: Role) -> ProjectDetail:
    info = repo.info()
    totals = repo.totals()
    return ProjectDetail(
        name=info.name,
        description=info.description,
        setup_type=info.setup_type,
        created_at=info.created_at,
        image_count=totals.images,
        annotated_count=totals.annotated,
        classes=repo.classes() if repo.tasks() else [],
        tasks=annotation_tasks.list_tasks(repo),
        annotation_style=info.annotation_style,
        org=org,
        role=str(role),
    )


def _unique_name(base: str = "Project") -> str:
    projects, store = get_settings().projects_dir, get_account_store()
    name, counter = base, 1
    while (projects / name).exists() or store.project_record(name) is not None:
        name, counter = f"{base}_{counter}", counter + 1
    return name


def ingest(
    repo: ProjectRepository,
    upload_id: str,
    user_id: int,
    target_fps: float,
    *,
    up_axis: UpAxis = "auto",
    jobs: JobBackend | None = None,
) -> ImportResult:
    """Move an upload's contents into a project and attach its annotations.

    Archives are unpacked first, so their images and annotation files are
    picked up like any others. Every file that does not make it in is
    reported with the reason, rather than silently dropped. A 3D scene is
    registered at once and converted by a job each, on ``jobs``; without one
    the viewer starts the conversion when the scene is first opened.
    """
    from visiofirm.services.importing import (
        ANNOTATION_SUFFIXES,
        ARCHIVE_SUFFIXES,
        import_annotations,
        is_label_png,
        measure,
        unpack_archive,
    )
    from visiofirm.utils.videoutils import get_video_metadata

    area = UploadArea.open(upload_id, user_id)
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    rejected: list[RejectedFile] = []

    for archive in sorted(area.path.iterdir()):
        if archive.is_file() and archive.suffix.lower() in ARCHIVE_SUFFIXES:
            try:
                unpack_archive(archive)
            except (ValidationFailed, OSError, zipfile.BadZipFile, tarfile.TarError) as exc:
                reason = exc.detail if isinstance(exc, ValidationFailed) else "not a readable archive"
                rejected.append(RejectedFile(filename=archive.name, reason=reason))
                archive.unlink(missing_ok=True)

    setup_type = repo.setup_type
    if setup_type.is_scene:
        scenes.require_support()
    image_suffixes = {e.lower() for e in VALID_IMAGE_EXTENSIONS}
    wanted = (
        VALID_VIDEO_EXTENSIONS
        if setup_type.is_video
        else VALID_SCENE_EXTENSIONS
        if setup_type.is_scene
        else image_suffixes
    )
    destination = repo.videos_dir if setup_type.is_video else repo.images_dir
    destination.mkdir(parents=True, exist_ok=True)
    kind = "video" if setup_type.is_video else "3D" if setup_type.is_scene else "image"
    # Label PNGs are a semantic task's annotations, not images.
    semantic = any(task.type.kind is AnnotationKind.MASK for task in repo.tasks())
    # PaddleOCR's recognition crops are assets of its labels, not new images
    # of an OCR project; its det/images copies are the source images themselves.
    ocr_project = any(task.type_key == "text_region" for task in repo.tasks())

    from visiofirm.services import responses as responses_service

    metadata: dict[str, dict[str, JsonValue]] = {}
    moved: list[Path] = []
    entries: list[tuple[Path, Path]] = []
    for item in sorted(area.path.rglob("*")):
        relative = item.relative_to(area.path)
        if not item.is_file() or any(part.startswith(".") for part in relative.parts):
            continue
        entries.append((item, relative))
    meta_files = [item for item, _relative in entries if responses_service.is_meta_file(item)]
    # Parse every sidecar before moving any media, so a malformed sidecar
    # rejects the upload without leaving files moved but unrecorded.
    for meta_file in meta_files:
        for name, meta in responses_service.parse_metadata_file(meta_file).items():
            faults = {key: fault for key, value in meta.items() if (fault := json_fault([key, value]))}
            metadata[name] = {key: value for key, value in meta.items() if key not in faults}
            rejected.extend(
                RejectedFile(filename=meta_file.name, reason=f"left out {key!r} of {name!r}: it {fault}")
                for key, fault in faults.items()
            )
    for meta_file in meta_files:
        meta_file.unlink(missing_ok=True)
    for item, relative in entries:
        if responses_service.is_meta_file(item):
            continue
        suffix = item.suffix.lower()
        if suffix in ANNOTATION_SUFFIXES or (semantic and is_label_png(relative)):
            continue
        if ocr_project and any(part.lower() == "rec" for part in relative.parts[:-1]):
            continue
        if suffix not in wanted:
            rejected.append(RejectedFile(filename=str(relative), reason=f"not a supported {kind} format"))
            continue
        target = destination / item.name
        if target.exists():
            rejected.append(
                RejectedFile(filename=str(relative), reason="the project already has a file with this name")
            )
            continue
        shutil.move(str(item), target)
        moved.append(target)

    new_images = 0
    new_videos = 0
    converting = 0
    if setup_type.is_scene:
        # Read in the background: a lidar sweep can take longer to read than
        # a request may last. Size comes from the file, so none is recorded.
        new_images = repo.add_images([(str(path.resolve()), 0, 0) for path in moved])
        if jobs is not None:
            added = repo.images_by_path()
            for path in moved:
                scenes.schedule(jobs, repo, added[str(path.resolve())].image_id, up_axis)
                converting += 1
    elif setup_type.is_video:
        for path in moved:
            meta = get_video_metadata(str(path))
            if not meta:
                logger.warning("Could not read video metadata for %s", path.name)
                rejected.append(RejectedFile(filename=path.name, reason="not a readable video"))
                path.unlink(missing_ok=True)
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
    else:
        measured = measure(moved)
        readable = {Path(path).name for path, _, _ in measured}
        for path in moved:
            if path.name not in readable:
                rejected.append(RejectedFile(filename=path.name, reason="not a readable image"))
                path.unlink(missing_ok=True)
        new_images = repo.add_images(measured)

    if metadata:
        responses_service.apply_upload_metadata(repo, metadata)
    annotated = import_annotations(repo, area.path, rejected=rejected)
    area.discard()
    return ImportResult(
        new_images=new_images,
        new_videos=new_videos,
        annotated_images=annotated,
        rejected=rejected,
        converting_scenes=converting,
    )


@router.get("", response_model=list[ProjectSummary], summary="List projects")
def list_projects(user: CurrentUser, accounts: Accounts) -> list[ProjectSummary]:
    """Every project in an organisation the signed-in account belongs to."""
    projects_dir = get_settings().projects_dir
    orgs = {org.org_id: (org, role) for org, role in accounts.organisations_for(user.id)}
    summaries = []
    for record in accounts.projects_visible_to(user.id):
        try:
            repo = ProjectRepository.open(projects_dir / record.name)
            info, totals = repo.info(), repo.totals()
        except Exception:  # noqa: BLE001 - one broken project must not hide the rest
            logger.exception("Skipping unreadable project %s", record.name)
            continue
        org, role = orgs[record.org_id]
        summaries.append(
            ProjectSummary(
                name=info.name,
                setup_type=info.setup_type,
                created_at=info.created_at,
                image_count=totals.images,
                annotated_count=totals.annotated,
                org=org.slug,
                role=str(role),
                visibility=record.visibility,
                archived=record.archived,
            )
        )
    return summaries


@router.get("/suggest-name", response_model=SuggestedName, summary="A project name that is still free")
async def suggest_name(user: CurrentUser) -> SuggestedName:
    return SuggestedName(name=_unique_name())


@router.post(
    "", response_model=ProjectDetail, status_code=status.HTTP_201_CREATED, summary="Create a project"
)
def create_project(body: ProjectCreate, user: CurrentUser, accounts: Accounts, jobs: Jobs) -> ProjectDetail:
    """Create a project, importing an upload into it when one is given.

    Declared ``def``: importing reads every image, which must not stall the
    event loop for everyone else.
    """
    require_scope("write")
    require_every_project("This token is limited to existing projects")
    template_doc = None
    if body.template:
        from visiofirm.services import templates as templates_service

        template = templates_service.get_template(body.template, user_id=user.id)
        template_doc = template.document
        if body.setup_type is None:
            kinds = {task.type for task in template_doc.tasks}
            if template.media == "video":
                if kinds == {"polygon"}:
                    setup = SetupType.VIDEO_SEGMENTATION
                elif kinds == {"keypoints"}:
                    setup = SetupType.VIDEO_KEYPOINTS
                else:
                    setup = SetupType.VIDEO_DETECTION
            elif template.media == "scene":
                setup = SetupType.SCENE_3D
            elif len(template_doc.tasks) != 1:
                setup = SetupType.MULTI_TASK
            else:
                kind = template_doc.tasks[0].type
                setup = {
                    "box": SetupType.BOUNDING_BOX,
                    "obb": SetupType.ORIENTED_BOUNDING_BOX,
                    "polygon": SetupType.SEGMENTATION,
                    "classification": SetupType.CLASSIFICATION,
                    "text_region": SetupType.OCR,
                    "mask": SetupType.SEMANTIC_SEGMENTATION,
                    "box3d": SetupType.BOUNDING_BOX_3D,
                    "keypoints": SetupType.VIDEO_KEYPOINTS,
                }.get(kind, SetupType.MULTI_TASK)
            body = body.model_copy(update={"setup_type": setup})
        elif body.setup_type.media != template.media:
            raise ValidationFailed(
                "The template's media does not match the project type",
                template=body.template,
                media=template.media,
            )
    if body.org:
        org = accounts.organisation_by_slug(body.org)
        role = accounts.role_in(org.org_id, user.id)
        if role is None or not role.can_write:
            raise AuthorizationFailed("You cannot create projects here", org=body.org)
    else:
        org, role = accounts.personal_organisation(user.id, user.username), Role.OWNER

    if body.setup_type.is_scene:
        scenes.require_support()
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
        if template_doc is not None:
            from sqlalchemy import delete

            from visiofirm.db.engine import transaction
            from visiofirm.db.tables import project_task
            from visiofirm.schema.service import apply_schema
            from visiofirm.schemas import SchemaUpdate

            # An empty preset task is replaced wholesale by the template's tasks.
            with transaction() as conn:
                conn.execute(delete(project_task).where(project_task.c.project_id == repo.project_id))
            doc = template_doc.model_copy(update={"media": repo.setup_type.media, "setup_type": None})
            apply_schema(
                repo,
                SchemaUpdate(document=doc, confirm=True, strategy="archive"),
                user_id=user.id,
                jobs=None,
                initial=True,
            )
            body = body.model_copy(update={"tasks": [], "classes": []})
        for task in body.tasks or []:
            annotation_tasks.add_task(repo, task)
        repo.add_classes(body.classes)
        if template_doc is None and body.setup_type is not None and body.setup_type.is_ocr and repo.tasks():
            from visiofirm.annotypes.ocr import TextRegionConfig

            preset = repo.task
            try:
                options = TextRegionConfig(language=body.ocr_language or "en").model_dump()
            except Exception as exc:  # noqa: BLE001 - bad BCP-47 code
                raise ValidationFailed(
                    "Not a valid BCP-47 language code", language=body.ocr_language
                ) from exc
            repo.update_task(preset.key, config=json.dumps(options))
        from visiofirm.schema.store import store_initial_document

        store_initial_document(repo, created_by=user.id)
        repo.images_dir.mkdir(parents=True, exist_ok=True)
        if body.setup_type.is_video:
            repo.videos_dir.mkdir(parents=True, exist_ok=True)
        imported = (
            ingest(repo, body.upload_id, user.id, body.target_fps, up_axis=body.up_axis, jobs=jobs)
            if body.upload_id
            else None
        )
    except Exception:
        repo.delete()
        shutil.rmtree(root, ignore_errors=True)
        raise
    detail = _detail(repo, org.slug, role)
    if imported:
        detail.rejected = imported.rejected
    return detail


@router.get("/{name}", response_model=ProjectDetail, summary="Project detail")
def get_project_detail(name: str, user: CurrentUser, repo: Projects, accounts: Accounts) -> ProjectDetail:
    record = accounts.authorise(project_root(name).name, user.id)
    org = accounts.organisation(record.org_id)
    return _detail(repo, org.slug, accounts.role_in(record.org_id, user.id))


@router.delete("/{name}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a project")
async def delete_project(name: str, user: CurrentUser) -> None:
    """Images, videos, annotations and versions, for good. Owners only; works on an archived project."""
    project_settings.delete(name, user.id)


# ------------------------------------------------------------------ settings
def _settings(name: str, user: User) -> ProjectSettings:
    return project_settings.read(open_project(name, user, write=False), user.id)


@router.get("/{name}/settings", response_model=ProjectSettings, summary="Project settings")
async def get_project_settings(name: str, user: CurrentUser, repo: ReadableProject) -> ProjectSettings:
    return project_settings.read(repo, user.id)


@router.patch("/{name}/settings", response_model=ProjectSettings, summary="Change project settings")
async def patch_project_settings(
    name: str, body: ProjectSettingsUpdate, user: CurrentUser, repo: Projects
) -> ProjectSettings:
    """Display name, description, labelling guide, annotation layout, pre-annotation defaults.

    Only the fields sent change. The folder -- the name in every URL -- never does.
    """
    project_settings.update(repo, user.id, body)
    return project_settings.read(repo, user.id)


@router.post("/{name}/archive", response_model=ProjectSettings, summary="Archive a project (read-only)")
async def archive_project(name: str, user: CurrentUser) -> ProjectSettings:
    """Hidden from the dashboard by default; it can still be read and exported, never changed."""
    project_settings.set_archived(name, user.id, True)
    return _settings(name, user)


@router.post("/{name}/unarchive", response_model=ProjectSettings, summary="Make an archived project writable")
async def unarchive_project(name: str, user: CurrentUser) -> ProjectSettings:
    project_settings.set_archived(name, user.id, False)
    return _settings(name, user)


@router.put("/{name}/visibility", response_model=ProjectSettings, summary="Change who can see a project")
async def set_visibility(name: str, body: VisibilityChange, user: CurrentUser) -> ProjectSettings:
    project_settings.set_visibility(name, user.id, body.visibility)
    return _settings(name, user)


@router.post("/{name}/transfer", response_model=ProjectOwner, summary="Transfer a project")
async def transfer_project(name: str, body: ProjectTransfer, user: CurrentUser) -> ProjectOwner:
    """To an organisation you own, or to a person's personal workspace. Their members' roles apply from then on."""
    org = project_settings.transfer(name, user.id, body)
    return ProjectOwner(org=org.slug, org_name=org.name)


@router.get(
    "/{name}/statistics", response_model=ProjectStatisticsOut, summary="Annotation progress and class balance"
)
def project_statistics(name: str, user: CurrentUser, repo: Projects) -> ProjectStatisticsOut:
    stats = repo.statistics()
    return ProjectStatisticsOut(
        total_images=stats.total_images,
        annotated_images=stats.annotated_images,
        non_annotated_images=stats.non_annotated_images,
        reviewed_images=stats.reviewed_images,
        class_distribution=stats.class_distribution,
        annotations_per_image=stats.annotations_per_image,
    )


@router.get(
    "/{name}/class-balance", response_model=ClassBalance, summary="Class balance and what to do about it"
)
def class_balance(name: str, user: CurrentUser, repo: ReadableTaskProject) -> ClassBalance:
    """Per class of one task (``?task=``, else the first): annotations, images, sizes (COCO
    small/medium/large), share and whether it is short; for video, frames and tracks; then the
    imbalance ratio and suggested next steps."""
    return compute_balance(repo)


@router.get("/{name}/classes", response_model=list[str], summary="List classes")
async def list_classes(name: str, user: CurrentUser, repo: TaskProject) -> list[str]:
    return repo.classes()


@router.post("/{name}/classes", response_model=ClassesResult, summary="Add classes")
async def add_classes(name: str, body: ClassesAdd, user: CurrentUser, repo: TaskProject) -> ClassesResult:
    check_class_change(repo, "add", {"classes": body.classes})
    return ClassesResult(added=repo.add_classes(body.classes), classes=repo.classes())


@router.put("/{name}/classes", response_model=list[str], summary="Reorder classes")
async def reorder_classes(name: str, body: ClassesOrder, user: CurrentUser, repo: TaskProject) -> list[str]:
    """Every class, in the order that numbers them in a YOLO export. Rename, merge and delete are below."""
    authorise_project(repo.folder, user.id, write=True, action="admin")
    return repo.reorder_classes(body.classes)


@router.put("/{name}/style", response_model=Saved, summary="Save annotation display style")
async def set_style(name: str, body: AnnotationStyle, user: CurrentUser, repo: Projects) -> Saved:
    project_settings.set_style(repo, body.style)
    return Saved()


@router.post("/{name}/imports", response_model=ImportResult, summary="Import an upload")
def import_upload(
    name: str, body: ImportRequest, user: CurrentUser, repo: Projects, jobs: Jobs
) -> ImportResult:
    """Add an upload's images, videos, 3D scenes and annotations to an existing project.

    Declared ``def`` for the same reason as project creation.
    """
    return ingest(repo, body.upload_id, user.id, body.target_fps, up_axis=body.up_axis, jobs=jobs)


def build_export(repo: ProjectRepository, body: ExportRequest, directory: Path) -> Path:
    """Write the dataset archive for ``body`` into ``directory`` and return its path."""
    from visiofirm.exporter import VFExporter

    source = repo
    if body.ref and body.ref != "main":
        source = versioning.snapshot(repo, body.ref)
    exporter = VFExporter(
        project=source,
        path=str(directory),
        format=body.format,
        tasks=body.tasks,
        selected_images=body.images or None,
        split_choices=body.split_choices,
        split_ratios=body.split_ratios,
        videos=body.videos or None,
        extract_frames=body.extract_frames,
        semantic=body.semantic,
    )
    return Path(exporter.export())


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
    settings = get_settings()
    settings.tmp_dir.mkdir(parents=True, exist_ok=True)
    archive = build_export(repo, body, settings.tmp_dir)
    background.add_task(archive.unlink, missing_ok=True)
    return FileResponse(archive, media_type="application/zip", filename=archive.name)


@router.get("/{name}/exports/{token}/{filename}", summary="Download an export built earlier")
def download_export(
    name: str, token: str, filename: str, user: CurrentUser, repo: ReadableProject
) -> FileResponse:
    """The archive the ``export_dataset`` tool or a bulk export built, for a day after;
    readable by anyone who may read the project."""
    archive = kept_exports.find(repo, token, filename)
    return FileResponse(archive, media_type="application/zip", filename=archive.name)
