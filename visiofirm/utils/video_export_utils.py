"""Dataset export writers for video projects.

Reads through :class:`~visiofirm.db.repository.ProjectRepository` instead of
raw SQL against the pre-1.4 table names, and carries videos as
:class:`VideoExport` records rather than nested dictionaries.

Two defects are corrected here and are called out because they change output:

* ``cv2`` was imported inside only two of the three functions that use it, so
  ``MASK_SEQUENCE`` raised ``NameError: name 'cv2' is not defined``.
* Frame extraction seeked to ``frame_number - 1``, treating stored frame
  numbers as 1-based.  ``ProjectRepository.register_frames`` numbers them from
  zero, so every extracted frame was the one before the annotated frame.

No splitting is supported: all annotated frames of the selected videos form a
single set.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import zipfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, FrameRecord, VideoRecord
from visiofirm.errors import ValidationFailed
from visiofirm.fields import load_values

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class VideoExport:
    """A video and the frames of it that carry annotations."""

    video: VideoRecord
    frames: tuple[FrameRecord, ...]

    @property
    def name(self) -> str:
        return self.video.name

    @property
    def size(self) -> tuple[int, int]:
        return self.video.width, self.video.height


@dataclass(frozen=True, slots=True)
class ExportOptions:
    """Caller choices every writer shares, whether or not it acts on them."""

    extract_frames: bool = False
    semantic: bool = False
    # A polygon task's objects as outlines; a box task's as boxes.
    polygons: bool = False


def _annotations(repo: ProjectRepository, exports: Sequence[VideoExport]) -> dict[int, list[Annotation]]:
    """Human annotations of every selected frame, keyed by frame image id.

    One query for the whole selection: asked per frame, a long clip costs a
    pooled connection and a round trip for each of its annotated frames.
    """
    return repo.annotations_by_image([frame.image_id for export in exports for frame in export.frames])


def _track_attributes(repo: ProjectRepository, video_id: int) -> dict[int, dict[str, Any]]:
    """Per-track attribute values of a video, by track id."""
    return {track.track_id: load_values(track.attributes) for track in repo.tracks(video_id)}


def _merged_attributes(annotation: Annotation, track_values: Mapping[int, dict[str, Any]]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    if annotation.track_id is not None:
        values.update(track_values.get(annotation.track_id, {}))
    if annotation.attributes:
        values.update(load_values(annotation.attributes))
    return values


def get_videos_and_frames(
    repo: ProjectRepository,
    selected_videos: Sequence[str] | None = None,
) -> list[VideoExport]:
    """Collect annotated frames for the selected videos (all when omitted)."""
    if selected_videos:
        # By filename, as the editor sends them, or by path on the server.
        wanted = set(selected_videos) | {str(Path(path).resolve()) for path in selected_videos}
        videos = [
            v for v in repo.videos() if Path(v.path).name in wanted or str(Path(v.path).resolve()) in wanted
        ]
    else:
        videos = repo.videos_with_annotations()

    exports = []
    for video in videos:
        frames = repo.annotated_frames(video.video_id)
        if not frames:
            logger.warning("No annotated frames for video %s", video.name)
            continue
        exports.append(VideoExport(video=video, frames=tuple(frames)))

    if not exports:
        raise ValidationFailed("No annotated videos found")

    logger.info(
        "Exporting %d videos with %d annotated frames", len(exports), sum(len(e.frames) for e in exports)
    )
    return exports


def extract_frame_image(video_path: str, frame_number: int, width: int, height: int) -> BytesIO:
    """Decode one frame as JPEG bytes. ``frame_number`` is zero-based."""
    import cv2

    capture = cv2.VideoCapture(video_path)
    if not capture.isOpened():
        raise ValidationFailed("Cannot open video", path=video_path)
    try:
        capture.set(cv2.CAP_PROP_POS_FRAMES, frame_number)
        ok, frame = capture.read()
    finally:
        capture.release()
    if not ok:
        raise ValidationFailed("Cannot read frame", path=video_path, frame=frame_number)

    frame = cv2.resize(frame, (width, height))
    encoded = BytesIO()
    Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).save(encoded, format="JPEG", quality=95)
    encoded.seek(0)
    return encoded


def _polygon_points(annotation: Annotation) -> np.ndarray | None:
    """Integer point array for fillPoly, or None when there is no polygon."""
    if annotation.polygon is None or len(annotation.polygon.points) < 6:
        return None
    return np.array(annotation.polygon.points).reshape(-1, 2).astype(np.int32)


def _add_videos_to_zip(zip_file: zipfile.ZipFile, exports: Sequence[VideoExport]) -> None:
    """Include the source videos under ``videos/``."""
    for export in exports:
        if not os.path.exists(export.video.path):
            logger.warning("Video file not found: %s", export.video.path)
            continue
        try:
            zip_file.write(export.video.path, f"videos/{export.name}")
        except OSError as exc:
            logger.error("Failed to add video %s: %s", export.name, exc)


def _maybe_extract(zip_file: zipfile.ZipFile, export: VideoExport, frame_number: int, arcname: str) -> bool:
    try:
        encoded = extract_frame_image(export.video.path, frame_number, *export.size)
    except ValidationFailed as exc:
        logger.error("Frame %s of %s: %s", frame_number, export.name, exc.detail)
        return False
    zip_file.writestr(arcname, encoded.getvalue())
    return True


def _video_categories(repo: ProjectRepository, category_ids: Mapping[str, int]) -> list[dict[str, Any]]:
    shape = repo.task.type_key
    schemas = repo.class_schemas()
    out: list[dict[str, Any]] = []
    for name, category_id in category_ids.items():
        category: dict[str, Any] = {"id": category_id, "name": name}
        schema = schemas.get(name)
        skeleton = schema.skeleton if schema is not None else None
        if shape == "keypoints" and skeleton is not None:
            category["keypoints"] = [point.name for point in skeleton.points]
            category["skeleton"] = [[left + 1, right + 1] for left, right in skeleton.edges]
        out.append(category)
    return out


def generate_coco_video_export(
    repo: ProjectRepository,
    exports: Sequence[VideoExport],
    options: ExportOptions,
) -> BytesIO:
    """COCO-style JSON across all annotated frames, with track ids, attributes and keypoints."""
    categories = repo.classes()
    category_ids = {name: index + 1 for index, name in enumerate(categories)}
    info = repo.info()
    annotations = _annotations(repo, exports)
    extract_frames = options.extract_frames

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        images_list, annotations_list, annotation_id = [], [], 1

        for export in exports:
            track_values = _track_attributes(repo, export.video.video_id)
            for frame in export.frames:
                image_id = f"{export.name}_{frame.frame_number:06d}"
                file_name = f"{image_id}.jpg" if extract_frames else None
                if extract_frames and not _maybe_extract(
                    zip_file, export, frame.frame_number, f"frames/{file_name}"
                ):
                    continue

                images_list.append(
                    {
                        "id": image_id,
                        "video_id": export.name,
                        "frame_index": frame.frame_number,
                        "file_name": file_name,
                        "width": export.video.width,
                        "height": export.video.height,
                    }
                )

                for annotation in annotations.get(frame.image_id, []):
                    entry: dict[str, Any] = {
                        "id": annotation_id,
                        "image_id": image_id,
                        "category_id": category_ids.get(annotation.label, 1),
                        "iscrowd": 0,
                        "area": 0,
                    }
                    if annotation.kind is AnnotationKind.KEYPOINTS:
                        from visiofirm.annotypes.keypoints import points_of

                        points = points_of(annotation)
                        entry["keypoints"] = [value for point in points for value in point]
                        entry["num_keypoints"] = sum(1 for _, _, v in points if v > 0)
                        if annotation.box is not None:
                            entry["bbox"] = list(annotation.box.xywh)
                            entry["area"] = annotation.box.area
                    elif options.polygons and annotation.polygon is not None:
                        outline = list(annotation.polygon.points)
                        entry["segmentation"] = [outline]
                        xs, ys = outline[0::2], outline[1::2]
                        entry["bbox"] = [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]
                        entry["area"] = (max(xs) - min(xs)) * (max(ys) - min(ys))
                    elif annotation.box is not None:
                        entry["bbox"] = list(annotation.box.xywh)
                        entry["area"] = annotation.box.area
                    if annotation.track_id is not None:
                        entry["track_id"] = annotation.track_id
                    attributes = _merged_attributes(annotation, track_values)
                    if attributes:
                        entry["attributes"] = attributes
                    annotations_list.append(entry)
                    annotation_id += 1

        coco = {
            "info": {
                "year": datetime.now().year,
                "Software": "VisioFirm",
                "contributor": "",
                "date_created": datetime.now().strftime("%Y-%m-%d"),
                "project_name": info.name,
                "project_description": info.description,
                "description": "Video annotations in COCO format",
            },
            "licenses": [
                {"id": 1, "url": "https://creativecommons.org/licenses/by/4.0/", "name": "CC BY 4.0"}
            ],
            "images": images_list,
            "annotations": annotations_list,
            "categories": _video_categories(repo, category_ids),
        }
        zip_file.writestr("annotations/coco_video.json", json.dumps(coco, indent=2))
        _add_videos_to_zip(zip_file, exports)

    buffer.seek(0)
    return buffer


def generate_mot_export(
    repo: ProjectRepository,
    exports: Sequence[VideoExport],
    options: ExportOptions,
) -> BytesIO:
    """MOT challenge TXT per video. Rotation is dropped: MOT is axis-aligned."""
    annotations = _annotations(repo, exports)

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for export in exports:
            lines = ["# frame, -1, left, top, width, height, 1.0, -1, -1, -1"]
            for frame in export.frames:
                if options.extract_frames:
                    _maybe_extract(
                        zip_file,
                        export,
                        frame.frame_number,
                        f"frames/{export.name}_{frame.frame_number:06d}.jpg",
                    )
                for annotation in annotations.get(frame.image_id, []):
                    box = annotation.box
                    if box is None:
                        continue
                    track_id = annotation.track_id if annotation.track_id is not None else -1
                    lines.append(
                        f"{frame.frame_number}, {track_id}, {box.x:.1f}, {box.y:.1f}, "
                        f"{box.width:.1f}, {box.height:.1f}, 1.0, -1, -1, -1"
                    )
            zip_file.writestr(f"annotations/{export.name}.txt", "\n".join(lines))
        _add_videos_to_zip(zip_file, exports)

    buffer.seek(0)
    return buffer


def generate_mask_sequence_export(
    repo: ProjectRepository,
    exports: Sequence[VideoExport],
    options: ExportOptions,
) -> BytesIO:
    """One PNG mask per annotated frame.

    ``semantic`` fills with the class id; otherwise each object gets its own
    instance id within the video.
    """
    import cv2

    class_ids = {name: index + 1 for index, name in enumerate(repo.classes())}
    annotations = _annotations(repo, exports)

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for export in exports:
            instances: dict[str, int] = {}
            width, height = export.size

            for frame in export.frames:
                basename = f"{export.name}_{frame.frame_number:06d}"
                if options.extract_frames:
                    _maybe_extract(zip_file, export, frame.frame_number, f"frames/{basename}.jpg")

                mask = np.zeros((height, width), dtype=np.uint8)
                for annotation in annotations.get(frame.image_id, []):
                    points = _polygon_points(annotation)
                    if points is None:
                        continue
                    if options.semantic:
                        fill = class_ids.get(annotation.label, 0)
                    else:
                        fill = instances.get(annotation.label, 0) + 1
                        instances[annotation.label] = fill
                    cv2.fillPoly(mask, [points], fill)

                encoded = BytesIO()
                Image.fromarray(mask).save(encoded, format="PNG")
                zip_file.writestr(f"masks/{basename}.png", encoded.getvalue())

        _add_videos_to_zip(zip_file, exports)

    buffer.seek(0)
    return buffer


def generate_mask_video_export(
    repo: ProjectRepository,
    exports: Sequence[VideoExport],
    options: ExportOptions,
) -> BytesIO:
    """An MP4 of binary masks per video, holding each mask until the next one.

    Annotations are sparse, so the most recent mask is carried forward across
    unannotated frames; frames before the first annotation stay black.  Class
    ids would not survive the codec, so ``semantic`` is refused here and
    belongs to ``MASK_SEQUENCE``.
    """
    import cv2

    if options.semantic:
        raise ValidationFailed(
            "Semantic masks cannot be written to video; export MASK_SEQUENCE instead",
            format="MASK_VIDEO",
        )

    annotations = _annotations(repo, exports)

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for export in exports:
            width, height = export.size
            capture = cv2.VideoCapture(export.video.path)
            if not capture.isOpened():
                logger.error("Cannot open video for mask export: %s", export.video.path)
                continue

            total = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if total <= 0:
                logger.warning("Video %s reports no frames", export.name)
                capture.release()
                continue

            # Masks are binary white: a greyscale class id would be invisible
            # and lossy codecs smear intermediate values.
            masks: dict[int, np.ndarray] = {}
            for frame in export.frames:
                mask = np.zeros((height, width), dtype=np.uint8)
                for annotation in annotations.get(frame.image_id, []):
                    points = _polygon_points(annotation)
                    if points is not None:
                        cv2.fillPoly(mask, [points], 255)
                masks[frame.frame_number] = mask

            handle, temp_path = tempfile.mkstemp(suffix=".mp4", prefix="visiofirm-mask-")
            os.close(handle)
            writer = cv2.VideoWriter(
                temp_path, cv2.VideoWriter_fourcc(*"mp4v"), export.video.fps or 30.0, (width, height)
            )
            try:
                carried = np.zeros((height, width), dtype=np.uint8)
                for index in range(total):
                    ok, frame_bgr = capture.read()
                    if not ok:
                        break
                    if options.extract_frames:
                        encoded = BytesIO()
                        Image.fromarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)).save(
                            encoded, format="JPEG", quality=95
                        )
                        zip_file.writestr(f"frames/{export.name}_{index:06d}.jpg", encoded.getvalue())
                    carried = masks.get(index, carried)
                    writer.write(cv2.cvtColor(carried, cv2.COLOR_GRAY2BGR))
            finally:
                writer.release()
                capture.release()

            try:
                zip_file.write(temp_path, f"masks/{export.name}_mask_video.mp4")
            finally:
                os.unlink(temp_path)

        _add_videos_to_zip(zip_file, exports)

    buffer.seek(0)
    return buffer


# The writers, by format; a polygon or box task picks its own (``visiofirm.annotypes.builtin``).
WRITERS: dict[str, Callable[[ProjectRepository, Sequence[VideoExport], ExportOptions], BytesIO]] = {
    "COCO_VIDEO": generate_coco_video_export,
    "MOT": generate_mot_export,
    "MASK_SEQUENCE": generate_mask_sequence_export,
    "MASK_VIDEO": generate_mask_video_export,
}
