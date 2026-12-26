"""Projects for scripts: list them, make one from local files, count what is in it, delete it.

    from visiofirm.projects import VFProjects

    project = VFProjects.new_project(
        classes=["car", "truck"], data="/path/to/images.zip", setup_type="Bounding Box", name="Cars"
    )
    VFProjects.list()
    VFProjects.get_project_overview("Cars")
    VFProjects.plot_project_overview("Cars", output_dir="/path/to/plots")

``data`` is an image, a folder or an archive (zip, tar or rar), and may hold
annotations beside the images. The project belongs to the first account of the
install.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable, Iterator, Sequence
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Literal, overload

import rarfile
from typing_extensions import TypedDict
from werkzeug.utils import secure_filename

from visiofirm.config import (
    PROJECTS_FOLDER,
    VALID_IMAGE_EXTENSIONS,
    VALID_SETUP_TYPES,
    VALID_VIDEO_EXTENSIONS,
)
from visiofirm.core.scratch import WorkingFolder
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import AnnotationKind, SetupType
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.services.imports.pictures import measure
from visiofirm.services.media.placing import Placed, add_images, add_video, placing, recorded
from visiofirm.services.media.probing import damage_in, read_video
from visiofirm.services.media.video_file import first_whole
from visiofirm.services.project_overview import ProjectOverview, drawn, overview_of

if TYPE_CHECKING:
    from matplotlib.figure import Figure

logger = logging.getLogger(__name__)


def _scripting_organisation() -> int:
    """The organisation a locally scripted project belongs to.

    Scripting has no signed-in session, so the project lands in the personal
    workspace of the first account on the install -- the only account, on a
    laptop. With no account at all there is nobody who could open the result,
    which is worth saying plainly rather than creating an orphan.
    """
    from visiofirm.db.organisations import get_organisation_store
    from visiofirm.db.schema import migrate
    from visiofirm.db.users import get_account_store

    migrate()
    accounts = get_account_store().users()
    if not accounts:
        raise ValidationFailed(
            "Create an account before creating projects: start VisioFirm and register at /auth/register"
        )
    owner = accounts[0]
    return get_organisation_store().personal_organisation(owner.id, owner.username).org_id


def generate_unique_project_name(projects_folder: str | Path = PROJECTS_FOLDER) -> str:
    """Generate a unique project name starting from 'Project'."""
    return ensure_unique_project_name("Project", projects_folder)


def ensure_unique_project_name(proposed_name: str, projects_folder: str | Path = PROJECTS_FOLDER) -> str:
    """The name as its folder's, with a counter when it is taken; "Project" when nothing of it can be kept."""
    from visiofirm.db.schema import migrate
    from visiofirm.services.project_names import is_taken

    migrate()
    taken = is_taken(projects_folder)
    safe_name = secure_filename(proposed_name) or "Project"
    base, ext = os.path.splitext(safe_name)
    name, counter = safe_name, 1
    while taken(name):
        name = f"{base}_{counter}{ext}"
        counter += 1
    return name


def extract_archive(file_path: str | Path, extract_path: str | Path) -> None:
    """Extract an archive (zip, tar, rar) to a folder, and remove the images in it that cannot be read.

    What would land outside the folder is left out and named in the log.
    """
    from visiofirm.services.imports.archive import UNPACKED, unpack_into

    archive, target = Path(file_path), Path(extract_path)
    try:
        if archive.suffix.lower() == ".rar":
            with rarfile.RarFile(archive) as rar_ref:
                rar_ref.extractall(target)
        elif archive.name.lower().endswith(UNPACKED):
            refused = unpack_into(archive, target, from_root=True)
            for name in refused:
                logger.warning("Not extracted, for it leads outside the folder or to no file: %s", name)
            if refused and not any(target.iterdir()):
                raise ValidationFailed(
                    "Nothing in the archive can be extracted: every entry leads outside the folder or to no file",
                    archive=archive.name,
                )
        else:
            raise ValidationFailed(
                "This kind of archive cannot be read: use zip, tar (also as gz, bz2 or xz) or rar",
                archive=archive.name,
            )
        found = (path for path in target.rglob("*") if path.is_file())
        images = [path for path in found if path.suffix.lower() in VALID_IMAGE_EXTENSIONS]
        for path, reason in measure(images).refused.items():
            path.unlink()
            logger.warning("Removed an extracted image: %s: %s", path, reason)
    except Exception as e:
        logger.error(f"Error extracting archive {file_path}: {e}")
        raise


def _copied(placed: Placed, files: Iterable[Path], folder: Path) -> Iterator[Path]:
    """Copies of these files in the project's folder, without those whose name one of its files has."""
    places = {folder / secure_filename(file.name): file for file in files}
    for place in places.keys() - recorded(placed.repo, places):
        placed.copy(places[place], place)
        yield place


def process_local_data_path(
    project: ProjectRepository, source_path: str | Path, class_list: Sequence[str] | None = None
) -> None:
    """Import a local file, archive or directory into a project.

    Images are copied into the project's ``images/`` folder, videos into
    ``videos/``, and any COCO/YOLO/TXT annotation files alongside them are
    parsed and attached.
    """
    from visiofirm.services.imports.archive import UNPACKED
    from visiofirm.services.imports.files import is_label_png
    from visiofirm.services.imports.project import import_annotations

    if not isinstance(project, ProjectRepository):
        raise ValidationFailed("process_local_data_path expects a ProjectRepository")

    source = Path(source_path)
    if not source.exists():
        raise ValidationFailed("Data path does not exist", path=str(source))

    with ExitStack() as unpacked:
        single = source.is_file()
        if single and source.name.lower().endswith((*UNPACKED, ".rar")):
            archive, source, single = source, unpacked.enter_context(WorkingFolder()).path / "data", False
            source.mkdir()
            extract_archive(str(archive), str(source))
        elif single and source.suffix.lower() not in VALID_IMAGE_EXTENSIONS:
            raise ValidationFailed("Unsupported file type", path=str(source))

        files = [source] if single else [f for f in source.rglob("*") if f.is_file()]
        project.images_dir.mkdir(parents=True, exist_ok=True)
        # Label PNGs are a semantic task's annotations, not images.
        semantic = not single and any(task.type.kind is AnnotationKind.MASK for task in project.tasks.all())
        images = (
            f
            for f in files
            if f.suffix.lower() in VALID_IMAGE_EXTENSIONS
            and not (semantic and is_label_png(f.relative_to(source)))
        )
        with placing(project) as placed:
            add_images(project, placed, measure(_copied(placed, images, project.images_dir)).images)
            logger.info("Added %d images from %s", len(placed.paths), source_path)
            if project.setup_type.is_video and not single:
                _add_videos(project, placed, files)
        if not single:
            import_annotations(project, source)


def _add_videos(project: ProjectRepository, placed: Placed, files: Iterable[Path]) -> None:
    project.videos_dir.mkdir(parents=True, exist_ok=True)
    videos = (f for f in files if f.suffix.lower() in VALID_VIDEO_EXTENSIONS)
    for target in _copied(placed, videos, project.videos_dir):
        if (read := read_video(target)) is None:
            logger.warning("Could not read video metadata for %s", target.name)
            continue
        begins_at = first_whole(str(target))
        if damage := damage_in(target, *read, begins_at):
            logger.warning("%s: %s", target.name, damage)
        video_id = add_video(project, placed, *read, begins_at)
        if video_id is not None:
            project.videos.register_frames(video_id)


class ProjectEntry(TypedDict):
    """A project in the list."""

    name: str
    title: str
    path: str
    creation_date: str
    setup_type: str


Projects = list[ProjectEntry]


class VFProjects:
    """Main API class for managing VisioFirm projects."""

    @classmethod
    def _missing_project_error(cls, name: str, projects_folder: str | Path = PROJECTS_FOLDER) -> ValueError:
        available = [p["name"] for p in cls.list(projects_folder=projects_folder)]
        if available:
            available_msg = ", ".join(available)
        else:
            available_msg = "no projects found"
        return ValueError(
            f"Project '{name}' not found. "
            f"Use `VFProjects.list()` to inspect available projects. "
            f"Currently available: {available_msg}"
        )

    @classmethod
    def list(cls, projects_folder: str | Path = PROJECTS_FOLDER) -> Projects:
        """Every project, newest first, as if its folder were in ``projects_folder``."""
        root = Path(projects_folder)
        projects: Projects = []
        for folder, info in ProjectRepository.catalogue():
            entry = root / folder
            projects.append(
                {
                    "name": folder,
                    "title": info.name,
                    "path": str(entry),
                    "creation_date": info.created_at,
                    "setup_type": str(info.setup_type),
                }
            )

        projects.sort(key=lambda item: item["creation_date"] or "", reverse=True)
        return projects

    @classmethod
    def new_project(
        cls,
        classes: Sequence[str],
        data: str | Path,
        setup_type: str,
        name: str | None = None,
        description: str = "",
        projects_folder: str | Path = PROJECTS_FOLDER,
    ) -> ProjectRepository:
        """Create a project and import what is at a local path.

        ``data`` is an image, a folder or an archive, with annotations beside the images if there are some.
        Without a ``name`` it is called "Project", "Project_1" and so on. Raises ``ValueError`` for what
        cannot be made: no classes, an unknown ``setup_type``, a path with nothing there.
        """
        if classes is None or len(classes) == 0:
            raise ValueError("classes must be a non-empty list")
        if data is None:
            raise ValueError("data is required")
        if setup_type is None:
            raise ValueError("setup_type is required")
        if not isinstance(classes, list):
            raise ValueError("classes must be a list")
        if setup_type not in VALID_SETUP_TYPES:
            raise ValueError(
                f"Unsupported setup_type: {setup_type}. Supported: {', '.join(sorted(VALID_SETUP_TYPES))}."
            )
        if not os.path.exists(data):
            raise ValueError(f"Data path does not exist: {data}")

        # Ensure projects folder exists
        os.makedirs(projects_folder, exist_ok=True)

        # Generate/ensure unique name
        if name is None:
            name = generate_unique_project_name(projects_folder)
        else:
            name = ensure_unique_project_name(name, projects_folder)

        # Create project path and instance
        project_path = os.path.join(projects_folder, secure_filename(name))
        project = ProjectRepository.create(
            project_path,
            name=name,
            setup_type=SetupType(setup_type),
            description=description,
            org_id=_scripting_organisation(),
        )
        project.classes.add(classes)
        logger.info(f"Added {len(classes)} classes to project {name}")

        # Import data
        process_local_data_path(project, data, classes)
        logger.info(f"Imported data from {data} to project {name}")

        logger.info(f"Created project: {name} at {project_path}")
        return project

    @overload
    @classmethod
    def get_project(
        cls, name: str, projects_folder: str | Path = PROJECTS_FOLDER, *, strict: Literal[True]
    ) -> ProjectRepository: ...
    @overload
    @classmethod
    def get_project(
        cls, name: str, projects_folder: str | Path = PROJECTS_FOLDER, strict: bool = False
    ) -> ProjectRepository | None: ...
    @classmethod
    def get_project(
        cls, name: str, projects_folder: str | Path = PROJECTS_FOLDER, strict: bool = False
    ) -> ProjectRepository | None:
        """The project of this name; without one ``None``, or with ``strict`` a ``ValueError`` that names the others."""
        folder = secure_filename(name)
        if folder:  # else the path would be that of the folder of all projects
            try:
                return ProjectRepository.open(Path(projects_folder) / folder)
            except NotFound:
                pass
        if strict:
            raise cls._missing_project_error(name, projects_folder=projects_folder)
        return None

    @classmethod
    def require_project(cls, name: str, projects_folder: str | Path = PROJECTS_FOLDER) -> ProjectRepository:
        """Retrieve an existing Project by name or raise a helpful error."""
        return cls.get_project(name, projects_folder, strict=True)

    @classmethod
    def get_project_overview(
        cls, name: str, projects_folder: str | Path = PROJECTS_FOLDER
    ) -> ProjectOverview:
        """Overview stats for a project, matching /dashboard/get_project_overview."""
        repo = cls.get_project(name, projects_folder)
        return {"error": "Project not found"} if repo is None else overview_of(repo, name)

    @classmethod
    def add_classes_to_project(
        cls, name: str, classes: Sequence[str], projects_folder: str | Path = PROJECTS_FOLDER
    ) -> bool:
        """Add classes to a project; ``ValueError`` without any, or without such a project."""
        if not isinstance(classes, list) or len(classes) == 0:
            raise ValueError("classes must be a non-empty list")
        project = cls.get_project(name, projects_folder)
        if not project:
            raise ValueError(f"Project '{name}' not found")
        project.classes.add(classes)
        logger.info(f"Added {len(classes)} classes to project '{name}': {classes}")
        return True

    @classmethod
    def plot_project_overview(
        cls,
        name: str,
        projects_folder: str | Path = PROJECTS_FOLDER,
        output_dir: str | Path | None = None,
        show: bool = True,
    ) -> Figure:
        """Plot the overview with matplotlib: shown, which blocks a script, and saved when ``output_dir`` is given."""
        repo = cls.get_project(name, projects_folder)
        if repo is None:
            raise ValueError("Project not found")
        data = overview_of(repo, name)

        import matplotlib.pyplot as plt

        fig = drawn(data)
        if output_dir:
            os.makedirs(output_dir, exist_ok=True)
            filepath = os.path.join(output_dir, f"{name}_overview.png")
            plt.savefig(filepath)
            logger.info(f"Plots saved to {filepath}")

        if show:
            plt.show()

        return fig

    @classmethod
    def delete_project(cls, name: str, projects_folder: str | Path = PROJECTS_FOLDER) -> bool:
        """Delete the project of exactly this name; whether there was one.

        Raises for a folder that is no project's, or not this one's, and leaves it.
        """
        from visiofirm.services.project_removal import remove_project

        try:
            remove_project(name, projects_folder)
        except NotFound:
            logger.warning("Project %s not found", name)
            return False
        logger.info("Deleted project %s", name)
        return True
