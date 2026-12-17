# visiofirm/projects.py
"""
VisioFirm Projects API Module

This module provides a Pythonic interface for managing projects, mirroring the web interface functionality.
It allows listing existing projects and creating new ones with optional data import from local paths (files, folders, archives).

Dependencies: Assumes the same environment as the Flask app, with access to config, models, utils, etc.
Supports setup types: 'Bounding Box', 'Oriented Bounding Box', 'Segmentation' (existing).
Future: 'Classification' can be added by extending Project model (e.g., annotations without geometry).

Usage:
    from visiofirm.projects import VFProjects
    from visiofirm.config import PROJECTS_FOLDER  # Optional, for custom folder

    # List projects
    projects = VFProjects.list(projects_folder=PROJECTS_FOLDER)

    # Create new project
    new_project = VFProjects.new_project(
        classes=['car', 'truck'],  # Required: non-empty list of class names
        data='/path/to/zip/or/folder/or/rar/or...',  # Required: path to data
        setup_type='Bounding Box',  # Required
        name='MyProject',  # Optional: auto-generates 'Project', 'Project_1', etc.
        description='A test project',  # Optional
        projects_folder=PROJECTS_FOLDER  # Optional: custom projects root
    )
    # Returns the Project instance

    # Get overview
    overview = VFProjects.get_project_overview('MyProject')

    # Plot overview
    VFProjects.plot_project_overview('MyProject', output_dir='/path/to/plots')
"""

import gc
import logging
import os
import shutil
import stat
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path

import rarfile
from werkzeug.utils import secure_filename

from visiofirm.config import (
    PROJECTS_FOLDER,
    VALID_IMAGE_EXTENSIONS,
    VALID_SETUP_TYPES,
    VALID_VIDEO_EXTENSIONS,
    get_cache_folder,
)
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import AnnotationKind, SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.utils.file_utils import is_valid_image

logger = logging.getLogger(__name__)


def _scripting_organisation() -> int:
    """The organisation a locally scripted project belongs to.

    Scripting has no signed-in session, so the project lands in the personal
    workspace of the first account on the install -- the only account, on a
    laptop. With no account at all there is nobody who could open the result,
    which is worth saying plainly rather than creating an orphan.
    """
    from visiofirm.db.accounts import get_account_store
    from visiofirm.db.schema import migrate

    migrate()
    store = get_account_store()
    accounts = store.users()
    if not accounts:
        raise ValidationFailed(
            "Create an account before creating projects: start VisioFirm and register at /auth/register"
        )
    owner = accounts[0]
    return store.personal_organisation(owner.id, owner.username).org_id


def generate_unique_project_name(projects_folder=PROJECTS_FOLDER):
    """Generate a unique project name starting from 'Project'."""
    base_name = "Project"
    name = base_name
    counter = 1
    while os.path.exists(os.path.join(projects_folder, name)):
        name = f"{base_name}_{counter}"
        counter += 1
    return name


def ensure_unique_project_name(proposed_name, projects_folder=PROJECTS_FOLDER):
    """Ensure the project name is unique by appending a counter if needed."""
    safe_name = secure_filename(proposed_name)
    full_path = os.path.join(projects_folder, safe_name)
    if not os.path.exists(full_path):
        return safe_name
    base, ext = os.path.splitext(safe_name)
    counter = 1
    while True:
        new_name = f"{base}_{counter}{ext if ext else ''}"
        full_path = os.path.join(projects_folder, new_name)
        if not os.path.exists(full_path):
            return new_name
        counter += 1


def extract_archive(file_path, extract_path):
    """Extract archive files (zip, tar, rar) to the specified path and validate images.
    Adapted from dashboard.py.
    """
    ext = os.path.splitext(file_path)[1].lower()
    try:
        if ext == ".zip":
            with zipfile.ZipFile(file_path, "r") as zip_ref:
                zip_ref.extractall(extract_path)
        elif ext in {".tar", ".tar.gz", ".tgz"}:
            with tarfile.open(file_path, "r:*") as tar_ref:
                tar_ref.extractall(extract_path)
        elif ext == ".rar":
            with rarfile.RarFile(file_path) as rar_ref:
                rar_ref.extractall(extract_path)
        # Validate and remove corrupted images
        for root, _, filenames in os.walk(extract_path):
            for fname in filenames:
                if os.path.splitext(fname)[1].lower() in VALID_IMAGE_EXTENSIONS:
                    full_path = os.path.join(root, fname)
                    if not is_valid_image(full_path):
                        os.remove(full_path)
                        logger.warning(f"Removed corrupted extracted image: {full_path}")
    except Exception as e:
        logger.error(f"Error extracting archive {file_path}: {e}")
        raise


def process_local_data_path(project, source_path, class_list=None):
    """Import a local file, archive or directory into a project.

    Images are copied into the project's ``images/`` folder, videos into
    ``videos/``, and any COCO/YOLO/TXT annotation files alongside them are
    parsed and attached.
    """
    from visiofirm.services.importing import import_annotations, is_label_png, measure

    repo = project if hasattr(project, "add_images") and hasattr(project, "images_dir") else None
    if repo is None:
        raise ValidationFailed("process_local_data_path expects a ProjectRepository")

    source = Path(source_path)
    if not source.exists():
        raise ValidationFailed("Data path does not exist", path=str(source))

    created_temp: Path | None = None
    try:
        if source.is_file():
            if source.suffix.lower() in {".zip", ".tar", ".tgz", ".rar"} or source.name.endswith(".tar.gz"):
                created_temp = Path(tempfile.mkdtemp(dir=get_cache_folder()))
                extract_archive(str(source), str(created_temp))
                source = created_temp
            elif source.suffix.lower() in VALID_IMAGE_EXTENSIONS:
                repo.images_dir.mkdir(parents=True, exist_ok=True)
                target = repo.images_dir / secure_filename(source.name)
                if not target.exists():
                    shutil.copy2(source, target)
                repo.add_images(measure([target]))
                return
            else:
                raise ValidationFailed("Unsupported file type", path=str(source))

        files = [f for f in source.rglob("*") if f.is_file()]

        repo.images_dir.mkdir(parents=True, exist_ok=True)
        copied = []
        # Label PNGs are a semantic task's annotations, not images.
        semantic = any(task.type.kind is AnnotationKind.MASK for task in repo.tasks())
        images = (
            f
            for f in files
            if f.suffix.lower() in VALID_IMAGE_EXTENSIONS
            and not (semantic and is_label_png(f.relative_to(source)))
        )
        for image in images:
            target = repo.images_dir / secure_filename(image.name)
            if not target.exists():
                shutil.copy2(image, target)
            copied.append(target)
        added = repo.add_images(measure(copied))
        logger.info("Added %d images from %s", added, source_path)

        if repo.setup_type.is_video:
            from visiofirm.domain import VideoRecord
            from visiofirm.utils.videoutils import get_video_metadata

            repo.videos_dir.mkdir(parents=True, exist_ok=True)
            for video in (f for f in files if f.suffix.lower() in VALID_VIDEO_EXTENSIONS):
                target = repo.videos_dir / secure_filename(video.name)
                if not target.exists():
                    shutil.copy2(video, target)
                meta = get_video_metadata(str(target))
                if not meta:
                    logger.warning("Could not read video metadata for %s", target.name)
                    continue
                video_id = repo.add_video(
                    VideoRecord(
                        video_id=0,
                        path=str(target.resolve()),
                        name=target.name,
                        duration=float(meta["duration"]),
                        fps=float(meta["fps"]),
                        frame_count=int(meta["frame_count"]),
                        width=int(meta["width"]),
                        height=int(meta["height"]),
                    )
                )
                repo.register_frames(video_id)

        import_annotations(repo, source)
    finally:
        if created_temp and created_temp.exists():
            shutil.rmtree(created_temp, ignore_errors=True)
            logger.info("Cleaned temp dir: %s", created_temp)


class VFProjects:
    """Main API class for managing VisioFirm projects."""

    @classmethod
    def _missing_project_error(cls, name, projects_folder=PROJECTS_FOLDER) -> ValueError:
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
    def list(cls, projects_folder=PROJECTS_FOLDER):
        """List every project under ``projects_folder``.

        Returns:
            list: dicts with name, path, creation_date and setup_type.
        """
        from visiofirm.db.repository import ProjectRepository

        root = Path(projects_folder)
        projects = []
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
        cls, classes, data, setup_type, name=None, description="", projects_folder=PROJECTS_FOLDER
    ):
        """
        Create a new project, importing data from a local path.

        Args:
            classes (list): Non-empty list of class names.
            data (str): Path to local data (file/archive or directory with images/annotations).
            setup_type (str): 'Bounding Box', 'Oriented Bounding Box', or 'Segmentation'.
            name (str, optional): Project name. If None, generates unique 'Project', 'Project_1', etc.
            description (str, optional): Project description.
            projects_folder (str, optional): Custom projects root folder.

        Returns:
            Project: The created Project instance.

        Raises:
            ValueError: If classes is empty, data/setup_type not provided, or data path issues.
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
        project.add_classes(classes)
        logger.info(f"Added {len(classes)} classes to project {name}")

        # Import data
        process_local_data_path(project, data, classes)
        logger.info(f"Imported data from {data} to project {name}")

        logger.info(f"Created project: {name} at {project_path}")
        return project

    @classmethod
    def get_project(cls, name, projects_folder=PROJECTS_FOLDER, strict=False):
        """Retrieve an existing Project by name.

        Returns:
            Project or None: If project exists.
        """
        from visiofirm.errors import NotFound

        project_path = Path(projects_folder) / secure_filename(name)
        try:
            return ProjectRepository.open(project_path)
        except NotFound:
            if strict:
                raise cls._missing_project_error(name, projects_folder=projects_folder) from None
            return None

    @classmethod
    def require_project(cls, name, projects_folder=PROJECTS_FOLDER):
        """Retrieve an existing Project by name or raise a helpful error."""
        return cls.get_project(name, projects_folder=projects_folder, strict=True)

    @classmethod
    def get_project_overview(cls, name, projects_folder=PROJECTS_FOLDER):
        """Overview stats for a project, matching /dashboard/get_project_overview."""
        from visiofirm.db.repository import ProjectRepository
        from visiofirm.errors import NotFound

        root = Path(projects_folder) / secure_filename(name)
        try:
            repo = ProjectRepository.open(root)
        except NotFound:
            return {"error": "Project not found"}

        info = repo.info()
        stats = repo.statistics()
        return {
            "name": name,
            "description": info.description,
            "setup_type": str(info.setup_type),
            "classes": repo.classes(),
            "total_images": stats.total_images,
            "annotated_images": stats.annotated_images,
            "non_annotated_images": stats.non_annotated_images,
            "class_distribution": stats.class_distribution,
            "annotations_per_image": stats.annotations_per_image,
        }

    @classmethod
    def add_classes_to_project(cls, name, classes, projects_folder=PROJECTS_FOLDER):
        """Add classes to an existing project via the Python API.

        Args:
            name (str): Project name.
            classes (list): List of class names to add.
            projects_folder (str, optional): Custom projects root folder.

        Returns:
            bool: True if added successfully.

        Raises:
            ValueError: If project not found or classes invalid.
        """
        if not isinstance(classes, list) or len(classes) == 0:
            raise ValueError("classes must be a non-empty list")
        project = cls.get_project(name, projects_folder)
        if not project:
            raise ValueError(f"Project '{name}' not found")
        project.add_classes(classes)
        logger.info(f"Added {len(classes)} classes to project '{name}': {classes}")
        return True

    @classmethod
    def plot_project_overview(cls, name, projects_folder=PROJECTS_FOLDER, output_dir=None, show=True):
        """Generate and display/save plots for project overview using matplotlib.

        Args:
            name: Project name.
            output_dir: Optional dir to save PNG.
            show: If True, plt.show() (blocks in scripts).

        Returns:
            matplotlib Figure.
        """
        data = cls.get_project_overview(name, projects_folder)
        if "error" in data:
            raise ValueError(data["error"])

        import matplotlib.pyplot as plt

        fig, axs = plt.subplots(1, 3, figsize=(15, 5))

        # Pie: Annotation status
        axs[0].pie(
            [data["annotated_images"], data["non_annotated_images"]],
            labels=["Annotated", "Non-annotated"],
            autopct="%1.1f%%",
        )
        axs[0].set_title("Image Annotation Status")

        # Bar: Class distribution
        classes = list(data["class_distribution"].keys())
        counts = list(data["class_distribution"].values())
        axs[1].bar(classes, counts)
        axs[1].set_title("Class Distribution")
        axs[1].tick_params(axis="x", rotation=45)

        # Hist: Annotations per image
        unique_counts = len(set(data["annotations_per_image"]))
        bins = min(10, unique_counts) if unique_counts > 0 else 1
        axs[2].hist(data["annotations_per_image"], bins=bins)
        axs[2].set_title("Annotations per Image")
        axs[2].set_xlabel("Number of Annotations")
        axs[2].set_ylabel("Number of Images")

        plt.tight_layout()

        if output_dir:
            os.makedirs(output_dir, exist_ok=True)
            filepath = os.path.join(output_dir, f"{name}_overview.png")
            plt.savefig(filepath)
            logger.info(f"Plots saved to {filepath}")

        if show:
            plt.show()

        return fig

    @classmethod
    def delete_project(cls, name, projects_folder=PROJECTS_FOLDER):
        """Delete a project by name.

        Returns:
            bool: True if deleted.
        """
        project_path = os.path.join(projects_folder, secure_filename(name))
        if os.path.exists(project_path):

            def _on_rm_error(func, path, exc_info):
                # On Windows, read-only flags can block deletion.
                try:
                    os.chmod(path, stat.S_IWRITE)
                    func(path)
                except Exception:
                    # Let outer retry logic handle lingering locks (e.g. sqlite handle still open).
                    pass

            last_err = None
            for _ in range(20):
                try:
                    shutil.rmtree(project_path, onerror=_on_rm_error)
                    if os.path.exists(project_path):
                        raise PermissionError(
                            f"Project folder still exists after deletion attempt: {project_path}"
                        )
                    logger.info(f"Deleted project {name}")
                    return True
                except PermissionError as e:
                    last_err = e
                    gc.collect()
                    time.sleep(0.25)
            if last_err:
                raise last_err
        logger.warning(f"Project {name} not found")
        return False
