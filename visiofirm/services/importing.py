"""Importing images, videos and third-party annotation files into a project.

The file parsers (``CocoAnnotationParser``, ``YoloAnnotationParser``,
``NameMatcher``) are unchanged -- they read formats, which has not changed.
What moves here is the persistence half, which used to be ~200 lines inside
``Project.parse_and_add_annotations`` writing SQL directly.

Coordinate handling is the subtle part: COCO stores absolute pixels, YOLO
stores normalised centre-form, and both have to land as absolute ``xywh``.
"""

from __future__ import annotations

import logging
import math
import os
from collections.abc import Iterable, Sequence
from pathlib import Path

from PIL import Image

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon, SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.utils.file_utils import CocoAnnotationParser, NameMatcher, YoloAnnotationParser

logger = logging.getLogger(__name__)

ANNOTATION_SUFFIXES = {".json", ".yaml", ".yml", ".txt"}


def measure(paths: Iterable[str | Path]) -> list[tuple[str, int, int]]:
    """Return ``(absolute_path, width, height)`` for each readable image."""
    measured: list[tuple[str, int, int]] = []
    for path in paths:
        try:
            with Image.open(path) as image:
                image.verify()
            with Image.open(path) as image:
                width, height = image.size
        except Exception as exc:  # noqa: BLE001 - a corrupt upload is not fatal
            logger.warning("Skipping unreadable image %s: %s", path, exc)
            continue
        measured.append((str(Path(path).resolve()), width, height))
    return measured


def _denormalise_box(values: Sequence[float], width: int, height: int) -> BBox:
    """YOLO centre-form, normalised, to absolute ``xywh``."""
    cx, cy, w, h = (float(v) for v in values)
    return BBox((cx - w / 2) * width, (cy - h / 2) * height, w * width, h * height)


def _obb_to_box(points: Sequence[float], width: int, height: int) -> tuple[BBox, float]:
    """Four normalised corners to an axis-aligned box plus a rotation."""
    xs = [points[i] * width for i in range(0, 8, 2)]
    ys = [points[i] * height for i in range(1, 8, 2)]
    box = BBox.from_xyxy(min(xs), min(ys), max(xs), max(ys))
    rotation = math.degrees(math.atan2(ys[1] - ys[0], xs[1] - xs[0]))
    return box, rotation


def _build(label: str, setup_type: SetupType, *, box=None, polygon=None, rotation=0.0) -> Annotation | None:
    try:
        if setup_type.kind is AnnotationKind.POLYGON:
            return Annotation(label=label, kind=AnnotationKind.POLYGON, polygon=polygon) if polygon else None
        if box is None:
            return None
        return Annotation(
            label=label,
            kind=setup_type.kind,
            box=box,
            rotation=rotation if setup_type.is_rotated else 0.0,
        )
    except ValidationFailed as exc:
        logger.debug("Dropping imported annotation for %r: %s", label, exc.detail)
        return None


def import_annotations(
    repo: ProjectRepository,
    source_dir: str | Path,
    *,
    matcher: NameMatcher | None = None,
) -> int:
    """Attach every annotation file under ``source_dir`` to matching images.

    Returns the number of images that received annotations.
    """
    setup_type = repo.setup_type
    if setup_type is SetupType.CLASSIFICATION:
        logger.info("Classification projects do not import geometry; skipping")
        return 0

    classes = repo.classes()
    matcher = matcher or NameMatcher(classes)
    by_name = {Path(image.path).name.lower(): image for image in repo.images()}
    if not by_name:
        return 0

    files = [
        Path(root) / name
        for root, _, names in os.walk(source_dir)
        for name in names
        if Path(name).suffix.lower() in ANNOTATION_SUFFIXES
    ]
    if not files:
        logger.info("No annotation files under %s", source_dir)
        return 0

    pending: dict[int, list[Annotation]] = {}

    def collect(image, annotation: Annotation | None) -> None:
        if annotation is not None:
            pending.setdefault(image.image_id, []).append(annotation)

    for path in (f for f in files if f.suffix.lower() == ".json"):
        try:
            parser = CocoAnnotationParser(str(path))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not read COCO file %s: %s", path.name, exc)
            continue
        for image in by_name.values():
            for raw in parser.get_annotations_for_image(Path(image.path).name):
                label = matcher.match(raw.get("category_name", ""))
                if not label:
                    continue
                box = BBox.from_sequence(raw["bbox"]) if raw.get("bbox") and len(raw["bbox"]) == 4 else None
                segmentation = raw.get("segmentation")
                polygon = None
                if segmentation:
                    flat = segmentation[0] if isinstance(segmentation[0], list) else segmentation
                    if len(flat) >= 6:
                        polygon = Polygon.from_flat(flat)
                collect(image, _build(label, setup_type, box=box, polygon=polygon))

    for path in (f for f in files if f.suffix.lower() in {".yaml", ".yml"}):
        try:
            parser = YoloAnnotationParser(str(path), str(source_dir))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not read YOLO config %s: %s", path.name, exc)
            continue
        for image in by_name.values():
            for raw in parser.get_annotations_for_image(Path(image.path).name):
                label = matcher.match(raw.get("category_name", ""))
                if not label:
                    continue
                box = polygon = None
                rotation = 0.0
                if raw.get("bbox_norm"):
                    box = _denormalise_box(raw["bbox_norm"], image.width, image.height)
                elif raw.get("obbox") and len(raw["obbox"]) == 8:
                    box, rotation = _obb_to_box(raw["obbox"], image.width, image.height)
                elif raw.get("segmentation"):
                    flat = raw["segmentation"]
                    scaled = [
                        flat[i] * (image.width if i % 2 == 0 else image.height) for i in range(len(flat))
                    ]
                    polygon = Polygon.from_flat(scaled) if len(scaled) >= 6 else None
                collect(image, _build(label, setup_type, box=box, polygon=polygon, rotation=rotation))

    for path in (f for f in files if f.suffix.lower() == ".txt"):
        image = next((img for name, img in by_name.items() if Path(name).stem == path.stem), None)
        if image is None:
            continue
        for line in path.read_text(errors="replace").splitlines():
            parts = line.split()
            if len(parts) < 5 or not parts[0].lstrip("-").isdigit():
                continue
            index = int(parts[0])
            if not 0 <= index < len(classes):
                continue
            label = classes[index]
            values = [float(v) for v in parts[1:]]
            box = polygon = None
            rotation = 0.0
            if len(values) == 4:
                box = _denormalise_box(values, image.width, image.height)
            elif len(values) == 8:
                box, rotation = _obb_to_box(values, image.width, image.height)
            elif len(values) >= 6 and len(values) % 2 == 0:
                scaled = [
                    values[i] * (image.width if i % 2 == 0 else image.height) for i in range(len(values))
                ]
                polygon = Polygon.from_flat(scaled)
            collect(image, _build(label, setup_type, box=box, polygon=polygon, rotation=rotation))

    for image_id, drawn in pending.items():
        repo.replace_annotations(image_id, drawn, user_id=None, mark_reviewed=False)

    logger.info("Imported annotations for %d images", len(pending))
    return len(pending)
