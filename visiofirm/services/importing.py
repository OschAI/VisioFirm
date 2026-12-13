"""Importing images, videos and third-party annotation files into a project.

The file parsers (``CocoAnnotationParser``, ``NameMatcher``) are unchanged
-- they read formats, which has not changed.
What moves here is the persistence half, which used to be ~200 lines inside
``Project.parse_and_add_annotations`` writing SQL directly.

Coordinate handling is the subtle part: COCO stores absolute pixels, YOLO
stores normalised centre-form, and both have to land as absolute ``xywh``.
"""

from __future__ import annotations

import logging
import math
import os
import shutil
import tarfile
import zipfile
from collections.abc import Iterable, Sequence
from functools import partial
from pathlib import Path, PurePosixPath

import yaml
from PIL import Image

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon, SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.utils.file_utils import CocoAnnotationParser, NameMatcher

logger = logging.getLogger(__name__)

ANNOTATION_SUFFIXES = {".json", ".yaml", ".yml", ".txt"}
ARCHIVE_SUFFIXES = {".zip", ".tar"}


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
                # A crowd's RLE mask (a dict) has no polygon; its bbox still serves box projects.
                if isinstance(segmentation, list) and segmentation:
                    flat = segmentation[0] if isinstance(segmentation[0], list) else segmentation
                    if len(flat) >= 6:
                        polygon = Polygon.from_flat(flat)
                collect(image, _build(label, setup_type, box=box, polygon=polygon))

    # A data.yaml names the label files' class indices; without one they index the project's classes.
    names = _yolo_names(f for f in files if f.suffix.lower() in {".yaml", ".yml"})
    for path in (f for f in files if f.suffix.lower() == ".txt"):
        image = next((img for name, img in by_name.items() if Path(name).stem == path.stem), None)
        if image is None:
            continue
        for line in path.read_text(errors="replace").splitlines():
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
