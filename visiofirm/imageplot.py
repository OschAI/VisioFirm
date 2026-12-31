"""Render an image with its annotations, for debugging a project by eye.

    from visiofirm.imageplot import VFImagePlot
    from visiofirm.projects import VFProjects

    VFImagePlot(project=VFProjects.get_project('MyProject'), image_name='img.jpg').plot()

Reads through :class:`~visiofirm.db.repository.ProjectRepository`, so geometry
arrives as :class:`~visiofirm.domain.Annotation` and the drawing code branches
on the annotation's own kind instead of re-querying the project's setup type
for every shape.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

from visiofirm.core.pictures import upright
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, ImageRecord
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.services.media.remover import match_image_by_name
from visiofirm.storage import local_path

if TYPE_CHECKING:
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure

logger = logging.getLogger(__name__)

# Matplotlib colours as ``tab10`` hands them out: red, green, blue in 0..1.
Colour = tuple[float, float, float, float]


class VFImagePlot:
    """Plot one image and its annotations.

    Args:
        project: project or repository holding the image.
        image_id: database id of the image.
        image_name: filename instead of an id; matched on stem.
        output_path: save a PNG here rather than displaying.
        show: display the figure when no ``output_path`` is given.
    """

    def __init__(
        self,
        project: ProjectRepository | str | Path,
        image_id: int | None = None,
        image_name: str | None = None,
        output_path: str | None = None,
        show: bool = False,
    ) -> None:
        if image_id is None and not image_name:
            raise ValidationFailed("Provide image_id or image_name")

        self.repo = ProjectRepository.of(project)
        self.project_name = self.repo.project.info().name
        self.output_path = output_path
        self.show = show and not output_path
        self.fig: Figure | None = None

        self.record = self._find(image_id, image_name)
        if not self._is_here():
            raise NotFound("Image file missing from disk", path=self.record.path)

        self.annotations = self.repo.annotations.of_image(self.record.image_id, predictions=False)
        self.preannotations = self.repo.annotations.of_image(self.record.image_id, predictions=True)
        logger.info(
            "Loaded %d annotations and %d predictions for %s",
            len(self.annotations),
            len(self.preannotations),
            self.record.path,
        )

    def _is_here(self) -> bool:
        try:
            return os.path.exists(local_path(self.record.path))
        except FileNotFoundError:
            return False

    def _find(self, image_id: int | None, image_name: str | None) -> ImageRecord:
        images = self.repo.images.all()
        if image_id is not None:
            match = next((image for image in images if image.image_id == image_id), None)
            if match is None:
                raise NotFound("Image not found", image_id=image_id)
            return match

        chosen = match_image_by_name(images, image_name or "")
        if chosen is None:
            raise NotFound("Image not found", image_name=image_name)
        return chosen

    def _draw(self, axis: Axes, annotation: Annotation, colour: Colour) -> None:
        """Draw one annotation, dispatching on its own geometry."""
        import matplotlib.patches as patches

        if annotation.kind is AnnotationKind.POLYGON and annotation.polygon is not None:
            points = annotation.polygon.points
            axis.add_patch(
                patches.Polygon(
                    list(zip(points[0::2], points[1::2])), linewidth=2, edgecolor=colour, facecolor="none"
                )
            )
            axis.text(points[0], points[1] - 5, annotation.label, color=colour, fontsize=8, weight="bold")
            return

        if annotation.box is None:
            return
        box = annotation.box
        axis.add_patch(
            patches.Rectangle(
                (box.x, box.y),
                box.width,
                box.height,
                angle=annotation.rotation if annotation.kind is AnnotationKind.OBBOX else 0.0,
                linewidth=2,
                edgecolor=colour,
                facecolor="none",
            )
        )
        axis.text(box.x, box.y - 5, annotation.label, color=colour, fontsize=8, weight="bold")

    def plot(self) -> Figure:
        """Render the figure. Returns the matplotlib Figure."""
        import matplotlib.pyplot as plt
        from PIL import Image as PILImage

        figure, axis = plt.subplots(1, figsize=(self.record.width / 100, self.record.height / 100))
        with PILImage.open(local_path(self.record.path)) as image:
            axis.imshow(upright(image))
        axis.set_title(f"{self.project_name} - {os.path.basename(self.record.path)}")

        palette = plt.get_cmap("tab10")
        for index, annotation in enumerate(self.annotations):
            self._draw(axis, annotation, palette(index % palette.N))

        axis.axis("off")
        self.fig = figure

        if self.output_path:
            destination = Path(self.output_path)
            destination.parent.mkdir(parents=True, exist_ok=True)
            figure.savefig(destination, bbox_inches="tight", dpi=150)
            logger.info("Wrote plot of %s to %s", self.record.path, destination)
            plt.close(figure)
        elif self.show:
            plt.show()

        return figure
