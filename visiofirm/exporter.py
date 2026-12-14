"""Dataset export API.

    from visiofirm.exporter import VFExporter
    from visiofirm.projects import VFProjects

    proj = VFProjects.get_project('MyProject')
    VFExporter(project=proj, path='/out', format='COCO').export()

Accepts either a :class:`~visiofirm.db.repository.ProjectRepository` or any
object exposing its ``root`` folder, and resolves both to a
repository.  Everything below this class reads through that repository rather
than the pre-1.4 table names.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from io import BytesIO
from pathlib import Path

from visiofirm.config import VALID_IMAGE_FORMATS, VALID_VIDEO_FORMATS
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.utils.export_3d import generate_kitti_export, generate_nuscenes_export
from visiofirm.utils.export_utils import (
    Splits,
    generate_classification_labels,
    generate_coco_export,
    generate_csv_export,
    generate_label_map_export,
    generate_mask_export,
    generate_pascal_voc_export,
    generate_yolo_export,
    split_images,
)
from visiofirm.utils.video_export_utils import generate_video_export, get_videos_and_frames

logger = logging.getLogger(__name__)

# Formats each geometry may be written as.  Bounding Box takes every 2D
# format, matching the long-standing behaviour: a MASK export of a box-only
# project yields empty masks rather than an error, and callers rely on that.
# The 3D formats are refused: a 2D box has no depth, so they came out empty.
_FORMATS_3D = {"KITTI_3D", "NUSCENES"}
_IMAGE_FORMATS: dict[SetupType, set[str]] = {
    SetupType.BOUNDING_BOX: VALID_IMAGE_FORMATS - _FORMATS_3D,
    SetupType.ORIENTED_BOUNDING_BOX: {"CSV", "YOLO"},
    SetupType.SEGMENTATION: {"COCO", "YOLO", "MASK"},
    SetupType.CLASSIFICATION: {"CSV"},
    # The 3D formats are the only ones that can carry a box3d; CSV writes the
    # 2D footprint, which is still useful for a sanity check.
    SetupType.BOUNDING_BOX_3D: _FORMATS_3D | {"CSV"},
    # A scene has no image plane, so no footprint to write as CSV.
    SetupType.SCENE_3D: _FORMATS_3D,
    # Label PNGs, or the masks as COCO-Stuff's RLE.
    SetupType.SEMANTIC_SEGMENTATION: {"MASK", "COCO"},
}

_WRITERS: dict[str, Callable[[ProjectRepository, Splits], BytesIO]] = {
    "COCO": generate_coco_export,
    "YOLO": generate_yolo_export,
    "PASCAL_VOC": generate_pascal_voc_export,
    "CSV": generate_csv_export,
    "MASK": generate_mask_export,
    "KITTI_3D": generate_kitti_export,
    "NUSCENES": generate_nuscenes_export,
}


class VFExporter:
    """Export a project's annotations to a ZIP in one of several formats.

    Args:
        project: project or repository to export.
        path: directory the ZIP is written into.
        format: image (``COCO``, ``YOLO``, ``PASCAL_VOC``, ``CSV``, ``MASK``,
            ``KITTI_3D``, ``NUSCENES``)
            or video (``COCO_VIDEO``, ``MOT``, ``COCO_SEG_VIDEO``,
            ``MASK_SEQUENCE``, ``MASK_VIDEO``) format.
        selected_images: absolute image paths; omit for every annotated image.
        split_choices / split_ratios: dataset splits (image projects only).
        videos: absolute video paths; omit for every annotated video.
        extract_frames: also write decoded frame JPEGs.
        semantic: ``MASK_SEQUENCE`` fills with class id rather than instance
            id; ``MASK_VIDEO`` refuses it, as a lossy codec cannot carry ids.
    """

    def __init__(
        self,
        project: ProjectRepository | str | Path,
        path: str,
        format: str,
        selected_images: list[str] | None = None,
        split_choices: list[str] | None = None,
        split_ratios: dict[str, int] | None = None,
        videos: list[str] | None = None,
        extract_frames: bool = False,
        semantic: bool = False,
    ) -> None:
        self.repo = ProjectRepository.of(project)
        info = self.repo.info()
        self.project_name = info.name
        self.project_description = info.description
        self.kind = info.setup_type

        self.videos = list(videos or [])
        self.is_video = self.kind.is_video

        # Video projects export every annotated video when none is named.
        if self.is_video and not self.videos:
            self.videos = [video.path for video in self.repo.videos_with_annotations()]
            if not self.videos:
                raise ValidationFailed("No annotated videos in this project", project=self.project_name)

        self._validate_format(format)

        destination = Path(path)
        if destination.is_file() or str(destination) == os.sep:
            raise ValidationFailed("path must be a directory", path=str(destination))

        self.path = destination
        self.format = format
        self.selected_images = selected_images
        self.split_choices = split_choices or ["train"]
        self.split_ratios = split_ratios or {"train": 100}
        self.extract_frames = extract_frames
        self.semantic = semantic

    def _validate_format(self, format: str) -> None:
        if self.is_video:
            if format not in VALID_VIDEO_FORMATS:
                raise ValidationFailed(
                    "Unknown video export format", format=format, known=sorted(VALID_VIDEO_FORMATS)
                )
            if format == "MOT" and self.kind is not SetupType.VIDEO_DETECTION:
                raise ValidationFailed("MOT export needs a video detection project")
            if format in {"MASK_SEQUENCE", "MASK_VIDEO"} and self.kind is not SetupType.VIDEO_SEGMENTATION:
                raise ValidationFailed("Mask exports need a video segmentation project")
            return

        if format not in VALID_IMAGE_FORMATS:
            raise ValidationFailed(
                "Unknown image export format", format=format, known=sorted(VALID_IMAGE_FORMATS)
            )
        allowed = _IMAGE_FORMATS.get(self.kind, set())
        if format not in allowed:
            raise ValidationFailed(
                f"{self.kind.value} projects cannot export as {format}", supported=sorted(allowed)
            )

    def _annotated_images(self) -> list[str]:
        """Absolute paths of annotated images that still exist on disk."""
        paths = [image.path for image in self.repo.annotated_images()]

        if self.selected_images:
            wanted = {os.path.basename(p) for p in self.selected_images}
            paths = [p for p in paths if os.path.basename(p) in wanted]

        present = [p for p in paths if os.path.exists(p)]
        if len(present) != len(paths):
            logger.warning("Skipping %d annotated image(s) missing from disk", len(paths) - len(present))
        if not present:
            raise ValidationFailed("No annotated images to export", project=self.project_name)
        return present

    def _generate_export(self) -> BytesIO:
        """Build the ZIP in memory."""
        if self.is_video:
            exports = get_videos_and_frames(self.repo, self.videos)
            return generate_video_export(
                self.repo,
                exports,
                self.format,
                extract_frames=self.extract_frames,
                semantic=self.semantic,
            )

        splits = split_images(self._annotated_images(), self.split_choices, self.split_ratios)

        # Classification has no geometry, so it takes the label writer rather
        # than the CSV geometry writer.  This used to be handed the raw image
        # list instead of the splits mapping and died on `.items()`.
        if self.kind is SetupType.CLASSIFICATION:
            return generate_classification_labels(self.repo, splits, output_format=self.format.lower())
        # A semantic project's masks are its label maps, not a white-on-black outline.
        if self.kind.is_semantic and self.format == "MASK":
            return generate_label_map_export(self.repo, splits)

        return _WRITERS[self.format](self.repo, splits)

    def export(self) -> str:
        """Write the ZIP and return its path."""
        self.path.mkdir(parents=True, exist_ok=True)
        payload = self._generate_export()

        suffix = "_video" if self.is_video else ""
        zip_path = self.path / f"{self.project_name}_{self.format}{suffix}.zip"
        zip_path.write_bytes(payload.getvalue())

        logger.info(
            "Exported %s (%s) for %s to %s",
            self.format,
            "video" if self.is_video else "image",
            self.project_name,
            zip_path,
        )
        return str(zip_path)
