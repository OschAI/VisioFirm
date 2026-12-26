"""
© VisioFirm https://github.com/OschAI/VisioFirm

VisioFirm Image Downloader API Module

This module provides a Pythonic interface for downloading (zipping) images from a project.

Usage:
    from visiofirm.imagedownloader import VFImageDownloader
    from visiofirm.projects import VFProjects

    proj = VFProjects.get_project('MyProject')
    downloader = VFImageDownloader(
        project=proj,
        path='/path/to/download/folder',  # Directory to save ZIP
        selected_images=None  # List of filenames; None for all
    )
    zip_path = downloader.download()  # Saves ZIP; returns path
"""

import logging
import os
import zipfile
from pathlib import Path

from visiofirm.core.frame_address import is_frame
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import ValidationFailed
from visiofirm.services.exports.archive import export_file, exporting, new_archive, note_missing

logger = logging.getLogger(__name__)


class VFImageDownloader:
    """
    API for zipping and saving images.

    Args:
        project: ProjectRepository instance.
        path: Directory to save ZIP (creates if needed; not root/file).
        selected_images: Optional list of filenames (e.g., ['img1.jpg']); None for all.
    """

    def __init__(
        self, project: ProjectRepository, path: str, selected_images: list[str] | None = None
    ) -> None:
        if not isinstance(project, ProjectRepository):
            raise ValidationFailed("project must be a ProjectRepository")
        path_obj = Path(path)
        if path_obj.is_file() or path == "/":
            raise ValidationFailed("path must be a non-root directory, not a file", path=path)
        self.project = project
        self.path = path_obj
        self.selected_images = selected_images or []

    def _get_images(self) -> list[str]:
        """Paths of the project's image files, all or the selected ones; a name it does not know is noted."""
        paths = [image.path for image in self.project.images.all() if not is_frame(image.path)]
        if not self.selected_images:
            return paths
        wanted = dict.fromkeys(os.path.basename(name) for name in self.selected_images)
        known = {os.path.basename(path) for path in paths}
        for name in wanted:
            if name not in known:
                note_missing(name)
        return [path for path in paths if os.path.basename(path) in wanted]

    def download(self) -> str:
        """Zip and save images; ``missing_files.txt`` in it names those that are gone. Returns ZIP filepath."""
        name = self.project.project.info().name
        zip_path = self.path / f"{name}_images.zip"
        with exporting(self.path) as files:
            added = 0
            archive = new_archive()
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
                for path in self._get_images():
                    found = export_file(path)
                    if found is not None:
                        zf.write(found, arcname=os.path.basename(path))
                        added += 1
            if not added:
                raise ValidationFailed(
                    "No images to download",
                    project=name,
                    selected=len(self.selected_images),
                )
            files.save(archive, zip_path)

        logger.info("Downloaded %d images for %s to %s", added, name, zip_path)
        return str(zip_path)
