"""Importing images, videos and third-party annotation files into a project.

The file parsers (``CocoAnnotationParser``, ``NameMatcher``) are unchanged
-- they read formats, which has not changed.
What moves here is the persistence half, which used to be ~200 lines inside
``Project.parse_and_add_annotations`` writing SQL directly.

Coordinate handling is the subtle part: COCO stores absolute pixels, YOLO
stores normalised centre-form, and both have to land as absolute ``xywh``.
"""

from __future__ import annotations

import json
import logging
import math
import os
import shutil
import tarfile
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Any

import cv2
import numpy as np
import yaml
from PIL import Image

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, ImageRecord, Mask, Polygon, SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.services import semantic
from visiofirm.utils.file_utils import CocoAnnotationParser, NameMatcher

logger = logging.getLogger(__name__)

ANNOTATION_SUFFIXES = {".json", ".yaml", ".yml", ".txt"}
ARCHIVE_SUFFIXES = {".zip", ".tar"}
# Where label PNGs sit beside a semantic dataset's images: VisioFirm's own
# export and Pascal VOC's ``SegmentationClass``. They are annotations, not images.
LABEL_FOLDERS = {"labels", "masks", "segmentationclass"}


def is_label_png(relative: Path) -> bool:
    """A PNG under a label folder of an upload: a semantic label map, not an image."""
    return relative.suffix.lower() == ".png" and any(p.lower() in LABEL_FOLDERS for p in relative.parts[:-1])


def _safe_member(name: str) -> PurePosixPath | None:
    """An archive member's path, or ``None`` when it would land outside the folder."""
    path = PurePosixPath(name.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or not path.parts:
        return None
    return path


def unpack_archive(archive: Path) -> None:
    """Extract a ``.zip`` or ``.tar`` next to itself, into a folder named after it, then delete it.

    Members that would escape the folder, links and anything else that is not
    a regular file are skipped, and the declared size is checked against the
    free disk before a byte is written.
    """
    target = archive.with_suffix("")
    bundle: zipfile.ZipFile | tarfile.TarFile
    if archive.suffix.lower() == ".zip":
        bundle = zipfile.ZipFile(archive)
        members = [
            (m.filename, m.file_size, partial(bundle.open, m)) for m in bundle.infolist() if not m.is_dir()
        ]
    else:
        bundle = tarfile.open(archive)
        members = [
            (m.name, m.size, partial(bundle.extractfile, m)) for m in bundle.getmembers() if m.isfile()
        ]
    with bundle:
        if sum(size for _, size, _ in members) > shutil.disk_usage(archive.parent).free:
            raise ValidationFailed("Not enough disk space to extract the archive", archive=archive.name)
        for name, _, open_member in members:
            relative = _safe_member(name)
            source = open_member() if relative is not None else None
            if source is None:
                continue
            destination = target.joinpath(*relative.parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with source, destination.open("wb") as sink:
                shutil.copyfileobj(source, sink)
    archive.unlink()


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


def _denormalise_points(values: Sequence[float], width: int, height: int) -> Polygon:
    """Normalised ``x y`` pairs to absolute pixels."""
    return Polygon.from_flat([v * (width if i % 2 == 0 else height) for i, v in enumerate(values)])


def _obb_to_box(corners: Polygon) -> tuple[BBox, float]:
    """Four corners to the box before it was turned, plus the rotation about its centre.

    This is the inverse of the exporter's ``_corners``. The extents of the
    turned corners would not do: they are larger than the box, and turning
    them again on export makes the object grow on every round trip.
    """
    xs, ys = corners.points[0::2], corners.points[1::2]
    sides = [math.hypot(xs[(i + 1) % 4] - xs[i], ys[(i + 1) % 4] - ys[i]) for i in range(4)]
    # Opposite sides are equal in a rectangle; hand-drawn corners are only close to one.
    along, across = (sides[0] + sides[2]) / 2, (sides[1] + sides[3]) / 2
    rotation = math.degrees(math.atan2(ys[1] - ys[0], xs[1] - xs[0]))
    return BBox(sum(xs) / 4 - along / 2, sum(ys) / 4 - across / 2, along, across), rotation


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


def _from_yolo(
    label: str, values: Sequence[float], setup_type: SetupType, image: ImageRecord
) -> Annotation | None:
    """One row of a YOLO label file, without its class id."""
    box = polygon = None
    rotation = 0.0
    if len(values) == 4:
        box = _denormalise_box(values, image.width, image.height)
    elif setup_type.kind is AnnotationKind.POLYGON:
        polygon = _denormalise_points(values, image.width, image.height)
    elif len(values) == 8:
        corners = _denormalise_points(values, image.width, image.height)
        if setup_type.is_rotated:
            box, rotation = _obb_to_box(corners)
        else:
            box = corners.bbox
    return _build(label, setup_type, box=box, polygon=polygon, rotation=rotation)


def _from_coco(label: str, raw: Mapping[str, Any], setup_type: SetupType) -> Annotation | None:
    """One annotation of a COCO file, reading only the geometry the project holds."""
    if setup_type.kind is not AnnotationKind.POLYGON:
        bbox = raw.get("bbox")
        box = BBox.from_sequence(bbox) if bbox and len(bbox) == 4 else None
        return _build(label, setup_type, box=box)

    # A crowd's RLE mask (a dict) has no polygon; its bbox still serves box projects.
    segmentation = raw.get("segmentation")
    if not isinstance(segmentation, list) or not segmentation:
        return None
    flat = segmentation[0] if isinstance(segmentation[0], list) else segmentation
    return _build(label, setup_type, polygon=Polygon.from_flat(flat) if len(flat) >= 6 else None)


def _yolo_names(configs: Iterable[Path]) -> dict[int, str] | None:
    """The class names of the first YOLO ``data.yaml`` that lists them, by index."""
    for path in sorted(configs):
        try:
            data = yaml.safe_load(path.read_text(errors="replace"))
        except (OSError, yaml.YAMLError) as exc:
            logger.warning("Could not read YOLO config %s: %s", path.name, exc)
            continue
        names = data.get("names") if isinstance(data, dict) else None
        if isinstance(names, list):
            return {index: str(name) for index, name in enumerate(names)}
        if isinstance(names, dict):
            return {index: str(name) for index, name in names.items() if isinstance(index, int)}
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
    if setup_type.is_semantic:
        return _import_label_maps(repo, Path(source_dir), matcher, by_name)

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
                try:
                    annotation = _from_coco(label, raw, setup_type)
                except (TypeError, ValueError, ValidationFailed) as exc:
                    # One bad annotation must not lose the rest of the dataset.
                    logger.warning("Skipping a %r of %s in %s: %s", label, image.path, path.name, exc)
                    continue
                collect(image, annotation)

    # A data.yaml names the label files' class indices; without one they index the project's classes.
    names = _yolo_names(f for f in files if f.suffix.lower() in {".yaml", ".yml"})
    for path in (f for f in files if f.suffix.lower() == ".txt"):
        stem = path.stem.lower()
        image = next((img for name, img in by_name.items() if Path(name).stem == stem), None)
        if image is None:
            continue
        for number, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            parts = line.split()
            if len(parts) < 5 or not parts[0].lstrip("-").isdigit():
                continue
            index = int(parts[0])
            if names is None:
                label = classes[index] if 0 <= index < len(classes) else None
            else:
                label = matcher.match(names[index]) if index in names else None
            if not label:
                continue
            try:
                annotation = _from_yolo(label, [float(v) for v in parts[1:]], setup_type, image)
            except (ValueError, ValidationFailed) as exc:
                # One bad row must not lose the rest of the dataset.
                logger.warning("Skipping row %d of %s: %s", number, path.name, exc)
                continue
            collect(image, annotation)

    for image_id, drawn in pending.items():
        repo.replace_annotations(image_id, drawn, user_id=None, mark_reviewed=False)

    logger.info("Imported annotations for %d images", len(pending))
    return len(pending)


# ------------------------------------------------------------------ semantic
def _label_names(source_dir: Path) -> dict[int, str] | None:
    """Index to class name from a ``classes.json`` (VisioFirm's export writes one)."""
    for path in sorted(source_dir.rglob("classes.json")):
        try:
            entries = json.loads(path.read_text(errors="replace"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Could not read %s: %s", path.name, exc)
            continue
        if isinstance(entries, list):
            return {
                int(e["id"]): str(e["name"])
                for e in entries
                if isinstance(e, dict) and isinstance(e.get("id"), int) and "name" in e
            }
    return None


def _coco_masks(raw: dict[str, object], label: str, height: int, width: int) -> np.ndarray | None:
    """A COCO annotation's pixels: its uncompressed RLE, or its polygons filled.

    A malformed one (runs that miss pixels, a polygon with an odd number of
    coordinates) is skipped with a warning, as an unreadable label PNG is.
    """
    segmentation = raw.get("segmentation")
    try:
        if isinstance(segmentation, dict) and isinstance(segmentation.get("counts"), list):
            found = Mask.from_values(segmentation)
            return semantic.decode(found) if (found.height, found.width) == (height, width) else None
        if isinstance(segmentation, list) and segmentation:
            rings = segmentation if isinstance(segmentation[0], list) else [segmentation]
            canvas = np.zeros((height, width), dtype=np.uint8)
            polygons = [
                np.asarray(r, dtype=np.float32).reshape(-1, 2).round().astype(np.int32) for r in rings
            ]
            cv2.fillPoly(canvas, [p for p in polygons if len(p) >= 3], 1)
            return canvas.astype(bool)
    except (ValidationFailed, ValueError) as exc:
        logger.warning("Skipped a malformed COCO %r: %s", label, exc)
        return None
    logger.debug("No pixels for a COCO %r (compressed RLE is not read)", label)
    return None


def _import_label_maps(
    repo: ProjectRepository, source_dir: Path, matcher: NameMatcher, by_name: dict[str, ImageRecord]
) -> int:
    """Label PNGs, and COCO files whose masks are RLE or polygons, onto a semantic project.

    A PNG's index ``i`` names the class ``classes.json`` gives it, matched to
    the project's by name; without one, index ``i + 1`` is the project's
    ``classes[i]``. 0 and 255 are unlabelled.
    """
    classes = repo.classes()
    by_stem = {Path(name).stem: image for name, image in by_name.items()}
    names = _label_names(source_dir)
    pending: dict[int, list[Annotation]] = {}

    # A PNG index to the project's: its class by name, or by position without classes.json.
    lookup = np.zeros(256, dtype=np.uint16)
    for index in range(1, semantic.VOID):
        name = (
            names.get(index) if names is not None else (classes[index - 1] if index <= len(classes) else None)
        )
        label = matcher.match(name) if name else None
        lookup[index] = classes.index(label) + 1 if label else 0

    for path in sorted(source_dir.rglob("*")):
        relative = path.relative_to(source_dir)
        image = by_stem.get(path.stem.lower())
        if image is None or not path.is_file() or not is_label_png(relative):
            continue
        try:
            indices = semantic.read_label_png(path.read_bytes(), image.height, image.width)
        except ValidationFailed as exc:
            logger.warning("Skipping %s: %s", relative, exc.detail)
            continue
        pending[image.image_id] = semantic.split(lookup[indices], classes)

    for path in sorted(source_dir.rglob("*.json")):
        if path.name == "classes.json":
            continue
        try:
            parser = CocoAnnotationParser(str(path))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not read COCO file %s: %s", path.name, exc)
            continue
        # Only the images the file annotates, and a map only once a mask lands on one.
        for coco_id, file_name in parser.images_dict.items():
            image = by_name.get(Path(file_name).name.lower())
            if image is None or coco_id not in parser.annotations_by_image:
                continue
            label_map: np.ndarray | None = None
            for raw in parser.get_annotations_for_image(file_name):
                label = matcher.match(raw.get("category_name", ""))
                pixels = _coco_masks(raw, label, image.height, image.width) if label else None
                if pixels is None:
                    continue
                if label_map is None:
                    label_map = np.zeros((image.height, image.width), dtype=np.uint16)
                label_map[pixels & (label_map == 0)] = classes.index(label) + 1
            if label_map is not None and label_map.any():
                pending[image.image_id] = semantic.split(label_map, classes)

    for image_id, masks in pending.items():
        repo.replace_annotations(image_id, masks, user_id=None, mark_reviewed=False)
    logger.info("Imported label maps for %d images", len(pending))
    return len(pending)
