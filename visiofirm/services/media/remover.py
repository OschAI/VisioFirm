"""
VisioFirm Image Remover API Module

This module provides a Pythonic interface for removing specific images from a project.

Usage:
    from visiofirm.imageremover import VFImageRemover
    from visiofirm.projects import VFProjects

    proj = VFProjects.get_project('MyProject')
    remover = VFImageRemover(
        project=proj,
        image_id=None,  # Optional: DB image_id (int)
        image_name=None  # Optional: Filename (str, with/without ext; fuzzy match)
    )
    success = remover.remove()  # Deletes file/DB entries; returns True if found/deleted
"""

import logging
from collections.abc import Sequence
from pathlib import Path

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import ImageRecord
from visiofirm.errors import ValidationFailed
from visiofirm.services.media.deletion import delete_images

logger = logging.getLogger(__name__)


def match_image_by_name(images: Sequence[ImageRecord], image_name: str) -> ImageRecord | None:
    """Find the image a filename refers to, with or without its extension.

    Callers name images the way they see them in the grid, so a stem is
    enough; an exact filename still wins over a partial one when both match.
    """
    wanted = Path(image_name).name.lower()
    stem = Path(image_name).stem.lower()
    candidates = [image for image in images if stem in Path(image.path).stem.lower()]
    exact = next((image for image in candidates if Path(image.path).name.lower() == wanted), None)
    chosen = exact or (candidates[0] if candidates else None)
    if chosen is not None and exact is None and len(candidates) > 1:
        logger.warning("Multiple images match %r; using %s", image_name, chosen.path)
    return chosen


class VFImageRemover:
    """
    API for removing a specific image.

    Args:
        project: ProjectRepository instance.
        image_id: Optional DB image_id (int; exact match).
        image_name: Optional filename (str; e.g., 'img.jpg' or 'img'; fuzzy by basename).
    """

    def __init__(
        self, project: ProjectRepository, image_id: int | None = None, image_name: str | None = None
    ) -> None:
        if not (image_id or image_name):
            raise ValidationFailed("Provide either image_id or image_name")
        if image_id and image_name:
            raise ValidationFailed(
                "Provide only one: image_id or image_name", image_id=image_id, image_name=image_name
            )
        self.project = project
        self.image_id = image_id
        self.image_name = image_name
        self.images_path = str(ProjectRepository.of(project).images_dir)

    def _find_image(self, repo: ProjectRepository) -> ImageRecord | None:
        """Locate the image by id or by filename."""
        images = repo.images.all()
        if self.image_id:
            return next((image for image in images if image.image_id == self.image_id), None)
        return match_image_by_name(images, self.image_name or "")

    def remove(self) -> bool:
        """Delete the image file and its database rows. True when removed."""
        repo = ProjectRepository.of(self.project)
        found = self._find_image(repo)
        if found is None:
            logger.warning("Image not found: id=%s name=%s", self.image_id, self.image_name)
            return False
        removed = bool(delete_images(repo, [found.image_id]))
        if removed:
            logger.info("Deleted image %s from project %s", found.image_id, repo.project.info().name)
        return removed
