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
import os
import shutil
import tarfile
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from functools import partial
from pathlib import Path, PurePosixPath

import cv2
import numpy as np
from PIL import Image

from visiofirm.annotypes import AnnotationType
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, ImageRecord, Mask, Polygon
from visiofirm.errors import ValidationFailed
from visiofirm.fields import ClassSchema
from visiofirm.schemas import RejectedFile
from visiofirm.services import semantic, workflow
from visiofirm.utils.file_utils import (
    BAD_GEOMETRY,
    MALFORMED,
    NO_CLASS,
    NO_GEOMETRY,
    NO_MATCHING_IMAGE,
    CocoAnnotationParser,
    NameMatcher,
    coco_box,
    coco_polygon,
    describe_skip_counts,
    file_error_reason,
    format_skip_counts,
    load_json,
    load_yolo_names,
)
from visiofirm.utils.formats import (
    CVAT_XML,
    DOTA,
    LABEL_STUDIO,
    LABELME,
    apply_attributes,
    detect_json_format,
    looks_like_dota_line,
    obb_from_corners,
)

logger = logging.getLogger(__name__)

ANNOTATION_SUFFIXES = {".json", ".yaml", ".yml", ".txt", ".xml"}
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
    """Four corners to the box before it was turned, plus the rotation about its centre."""
    (x, y, width, height), rotation = obb_from_corners(list(corners.points))
    return BBox(x, y, width, height), rotation


def _build(
    label: str,
    kind: AnnotationType,
    *,
    box: BBox | None = None,
    polygon: Polygon | None = None,
    rotation: float = 0.0,
) -> Annotation | None:
    """What the task's type keeps of a shape read from a file; ``None`` when it keeps nothing."""
    try:
        return kind.from_import(
            label, box=box, polygon=polygon.points if polygon is not None else None, rotation=rotation
        )
    except ValidationFailed as exc:
        logger.debug("Dropping imported annotation for %r: %s", label, exc.detail)
        return None


def _from_yolo(
    label: str, values: Sequence[float], kind: AnnotationType, image: ImageRecord
) -> Annotation | None:
    """One row of a YOLO label file, without its class id."""
    if hasattr(kind, "from_yolo"):
        return kind.from_yolo(label, values, image.width, image.height)
    box = polygon = None
    rotation = 0.0
    if len(values) == 4:
        box = _denormalise_box(values, image.width, image.height)
    elif kind.kind is AnnotationKind.POLYGON:
        polygon = _denormalise_points(values, image.width, image.height)
    elif len(values) == 8:
        corners = _denormalise_points(values, image.width, image.height)
        if kind.kind is AnnotationKind.OBBOX:
            box, rotation = _obb_to_box(corners)
        else:
            box = corners.bbox
    return _build(label, kind, box=box, polygon=polygon, rotation=rotation)


def _from_coco(label: str, raw: Mapping[str, object], kind: AnnotationType) -> Annotation | None:
    """One annotation of a COCO file, reading only the geometry the task holds."""
    if hasattr(kind, "from_coco"):
        return kind.from_coco(label, raw)
    if kind.kind is AnnotationKind.POLYGON:
        return _build(label, kind, polygon=coco_polygon(raw))
    return _build(label, kind, box=coco_box(raw))


def _bump(counts: dict[str, int], reason: str) -> None:
    counts[reason] = counts.get(reason, 0) + 1


def _warn_skipped(filename: str, noun: str, total: int, counts: Mapping[str, int]) -> None:
    """One summary warning per file, however many entries it skipped."""
    skipped = sum(counts.values())
    if skipped:
        logger.warning(
            "%s: skipped %d of %d %s (%s)", filename, skipped, total, noun, format_skip_counts(counts)
        )


def _ignore_file(rejected: list[RejectedFile] | None, filename: str, reason: str) -> None:
    """A whole file that is not annotations this import can use."""
    logger.warning("%s: ignored (%s)", filename, reason)
    if rejected is not None:
        rejected.append(RejectedFile(filename=filename, reason=reason))


def _report_skips(
    rejected: list[RejectedFile] | None,
    filename: str,
    total: int,
    counts: Mapping[str, int],
    *,
    imported: int,
    captions: bool = False,
) -> None:
    """Log the file's skipped entries once, and report it if nothing was imported from it."""
    _warn_skipped(filename, "annotations", total, counts)
    skipped = sum(counts.values())
    if rejected is not None and total and imported == 0 and skipped >= total:
        rejected.append(
            RejectedFile(
                filename=filename,
                reason=describe_skip_counts(counts, total, captions=captions),
            )
        )


def _report_left_out(rejected: list[RejectedFile] | None, filename: str, left_out: Mapping[str, int]) -> None:
    """Say what of a file's annotations could not be stored, though they were imported."""
    if left_out:
        reason = f"imported without what cannot be stored: {format_skip_counts(left_out)}"
        logger.warning("%s: %s", filename, reason)
        if rejected is not None:
            rejected.append(RejectedFile(filename=filename, reason=reason))


def _yolo_names(
    configs: Iterable[Path],
    rejected: list[RejectedFile] | None,
    source_dir: Path,
) -> dict[int, str] | None:
    """The class names of the first YOLO ``data.yaml`` that lists them, by index."""
    names: dict[int, str] | None = None
    for path in sorted(configs):
        try:
            parsed = load_yolo_names(path)
        except ValueError as exc:
            _ignore_file(rejected, str(path.relative_to(source_dir)), file_error_reason(exc))
            continue
        if names is None:
            names = parsed
    return names


def import_annotations(
    repo: ProjectRepository,
    source_dir: str | Path,
    *,
    matcher: NameMatcher | None = None,
    rejected: list[RejectedFile] | None = None,
) -> int:
    """Attach every annotation file under ``source_dir`` to matching images.

    Returns the number of images that received annotations. They go to the
    task ``repo`` is bound to, else the first: only that task's work on a
    matched image is replaced.

    Files or entries that cannot be used are skipped with one summary warning
    per file; wholly ignored annotation files are appended to ``rejected`` when
    given.
    """
    repo = repo.for_task(repo.task)
    kind = repo.task.type
    if not kind.importers:
        logger.info("%s tasks do not import from dataset files; skipping", kind.label)
        return 0

    classes = repo.classes()
    schemas = repo.class_schemas()
    matcher = matcher or NameMatcher(classes)
    source = Path(source_dir)
    if repo.setup_type.media == "video":
        return _import_video_files(repo, kind, source, matcher, schemas, rejected=rejected)
    by_name = {Path(image.path).name.lower(): image for image in repo.images()}
    if not by_name:
        return 0
    if kind.key == "text_region":
        from visiofirm.utils.ocr_formats import import_ocr_annotations

        return import_ocr_annotations(repo, source, matcher=matcher, rejected=rejected)
    if kind.kind is AnnotationKind.MASK:
        return _import_label_maps(repo, source, matcher, by_name, rejected=rejected)

    files = [
        Path(root) / name
        for root, _, names in os.walk(source)
        for name in names
        if Path(name).suffix.lower() in ANNOTATION_SUFFIXES
    ]
    if not files:
        logger.info("No annotation files under %s", source_dir)
        return 0
    exact_by_name = {Path(image.path).name: image for image in by_name.values()}

    pending: dict[int, list[Annotation]] = {}

    def collect(image, annotation: Annotation | None) -> None:
        if annotation is not None:
            pending.setdefault(image.image_id, []).append(annotation)

    coco_files: list[Path] = []
    labelme_files: list[Path] = []
    labelme_names: set[str] = set()
    for path in (f for f in files if f.suffix.lower() == ".json"):
        filename = str(path.relative_to(source))
        try:
            document = load_json(path)
        except ValueError as exc:
            _ignore_file(rejected, filename, file_error_reason(exc))
            continue
        detected = detect_json_format(document)
        if detected == LABEL_STUDIO:
            if LABEL_STUDIO in kind.importers:
                from visiofirm.utils.formats.labelstudio import import_label_studio_files

                imported_ls = import_label_studio_files(
                    repo, [path], by_name, matcher, schemas, rejected=rejected
                )
                for image_id, items in imported_ls.items():
                    pending.setdefault(image_id, []).extend(items)
            else:
                _ignore_file(rejected, filename, "Label Studio files are not imported for this task")
            continue
        if detected == LABELME:
            if LABELME in kind.importers:
                labelme_files.append(path)
                labelme_names.update(
                    str(s.get("label") or "") for s in document["shapes"] if isinstance(s, dict)
                )
            else:
                _ignore_file(rejected, filename, "LabelMe files are not imported for this task")
            continue
        coco_files.append(path)

    if labelme_files:
        from visiofirm.utils.formats.labelme import import_labelme_files

        # One file per image: which classes the dataset has takes them all.
        labels = matcher.among(sorted(labelme_names))
        imported_lm = import_labelme_files(repo, labelme_files, by_name, labels, schemas, rejected=rejected)
        for image_id, items in imported_lm.items():
            pending.setdefault(image_id, []).extend(items)

    for path in coco_files:
        filename = str(path.relative_to(source))
        try:
            parser = CocoAnnotationParser(str(path))
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the import
            _ignore_file(rejected, filename, file_error_reason(exc))
            continue
        counts: dict[str, int] = dict(parser.skip_counts)
        left_out: dict[str, int] = {}
        imported = 0
        labels = matcher.among(parser.categories.values())
        for image_id, entries in parser.annotations_by_image.items():
            file_name = parser.images_dict.get(image_id)
            image = exact_by_name.get(file_name) if isinstance(file_name, str) else None
            for raw in entries:
                label = labels.match(parser.categories.get(raw.get("category_id"), "unknown"))
                if not label:
                    _bump(counts, NO_CLASS)
                    continue
                if image is None:
                    _bump(counts, NO_MATCHING_IMAGE)
                    continue
                try:
                    annotation = _from_coco(label, raw, kind)
                    if annotation is not None:
                        annotation = apply_attributes(
                            annotation, raw.get("attributes"), schemas.get(label), left_out
                        )
                except (TypeError, ValueError, ValidationFailed):
                    _bump(counts, BAD_GEOMETRY)
                    continue
                if annotation is None:
                    _bump(counts, NO_GEOMETRY)
                    continue
                collect(image, annotation)
                imported += 1
        _report_skips(
            rejected,
            filename,
            parser.total_annotations,
            counts,
            imported=imported,
            captions=parser.is_captions,
        )
        _report_left_out(rejected, filename, left_out)

    xml_files = [f for f in files if f.suffix.lower() == ".xml"]
    if xml_files and CVAT_XML in kind.importers:
        from visiofirm.utils.formats.cvat import import_cvat_images

        for image_id, items in import_cvat_images(
            repo, xml_files, by_name, matcher, schemas, rejected=rejected
        ).items():
            pending.setdefault(image_id, []).extend(items)

    txt_files: list[Path] = []
    dota_files: list[Path] = []
    for path in (f for f in files if f.suffix.lower() == ".txt"):
        if DOTA in kind.importers:
            try:
                preview = path.read_text(encoding="utf-8", errors="replace").splitlines()[:100]
            except OSError:
                preview = []
            if any(looks_like_dota_line(line) for line in preview if line.strip()):
                dota_files.append(path)
                continue
        txt_files.append(path)
    if dota_files:
        from visiofirm.utils.formats.dota import import_dota_files

        for image_id, items in import_dota_files(
            repo, dota_files, by_name, matcher, schemas, rejected=rejected
        ).items():
            pending.setdefault(image_id, []).extend(items)

    # A data.yaml names the label files' class indices; without one they index the project's classes.
    names = _yolo_names((f for f in files if f.suffix.lower() in {".yaml", ".yml"}), rejected, source)
    yolo_labels = matcher.among((names or {}).values())
    for path in txt_files:
        filename = str(path.relative_to(source))
        stem = path.stem.lower()
        image = next((img for name, img in by_name.items() if Path(name).stem == stem), None)
        if image is None:
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as exc:
            _ignore_file(rejected, filename, f"could not be read: {exc.strerror or exc}")
            continue
        counts = {}
        total = 0
        for line in lines:
            if not line.strip():
                continue
            total += 1
            parts = line.split()
            if len(parts) < 5 or not parts[0].lstrip("-").isdigit():
                _bump(counts, MALFORMED)
                continue
            index = int(parts[0])
            if names is None:
                label = classes[index] if 0 <= index < len(classes) else None
            else:
                label = yolo_labels.match(names[index]) if index in names else None
            if not label:
                _bump(counts, NO_CLASS)
                continue
            try:
                annotation = _from_yolo(label, [float(v) for v in parts[1:]], kind, image)
                if annotation is not None:
                    annotation = apply_attributes(annotation, None, schemas.get(label))
            except (ValueError, ValidationFailed):
                _bump(counts, BAD_GEOMETRY)
                continue
            if annotation is None:
                _bump(counts, NO_GEOMETRY)
                continue
            collect(image, annotation)
        _warn_skipped(filename, "rows", total, counts)

    if pending:
        from visiofirm.services import runs

        human_pending = {
            image_id: drawn
            for image_id, drawn in pending.items()
            if any(item.confidence is None for item in drawn)
        }
        run = runs.create_import_run(repo, human_pending, model=kind.key, source=source.name)
        human_images: list[int] = []
        for image_id, drawn in pending.items():
            human = [item for item in drawn if item.confidence is None]
            predictions = [item for item in drawn if item.confidence is not None]
            if human:
                repo.replace_annotations(
                    image_id,
                    drawn,
                    user_id=None,
                    mark_reviewed=False,
                    keep_predictions=True,
                    run_id=run.id,
                )
                human_images.append(image_id)
            elif predictions:
                # Predictions alone never replace a person's work; they replace old proposals.
                repo.replace_predictions(image_id)
                repo.add_predictions(image_id, predictions, origin="import", run_id=run.id)
        workflow.imported(repo, human_images)
    else:
        workflow.imported(repo, [])

    logger.info("Imported annotations for %d images", len(pending))
    return len(pending)


def _import_video_files(
    repo: ProjectRepository,
    kind: AnnotationType,
    source: Path,
    matcher: NameMatcher,
    schemas: Mapping[str, ClassSchema],
    *,
    rejected: list[RejectedFile] | None = None,
) -> int:
    """CVAT XML video tracks into a video project."""
    if CVAT_XML not in kind.importers:
        logger.info("%s tasks do not import CVAT video tracks; skipping", kind.label)
        return 0
    files = [
        Path(root) / name
        for root, _, names in os.walk(source)
        for name in names
        if Path(name).suffix.lower() == ".xml"
    ]
    if not files:
        logger.info("No CVAT XML files under %s", source)
        return 0
    from visiofirm.utils.formats.cvat import import_cvat_videos

    return import_cvat_videos(repo, files, matcher, schemas, rejected=rejected)


# ------------------------------------------------------------------ semantic
def _label_names(source_dir: Path, rejected: list[RejectedFile] | None = None) -> dict[int, str] | None:
    """Index to class name from a ``classes.json`` (VisioFirm's export writes one)."""
    for path in sorted(source_dir.rglob("classes.json")):
        filename = str(path.relative_to(source_dir))
        try:
            entries = load_json(path)
        except ValueError as exc:
            _ignore_file(rejected, filename, file_error_reason(exc))
            continue
        if not isinstance(entries, list):
            _ignore_file(rejected, filename, "not a classes.json: expected a JSON list")
            continue
        names: dict[int, str] = {}
        counts: dict[str, int] = {}
        for entry in entries:
            if (
                isinstance(entry, dict)
                and isinstance(entry.get("id"), int)
                and isinstance(entry.get("name"), str)
            ):
                names[entry["id"]] = entry["name"]
            else:
                _bump(counts, MALFORMED)
        _warn_skipped(filename, "entries", len(entries), counts)
        return names
    return None


def _coco_masks(
    raw: Mapping[str, object], label: str, height: int, width: int
) -> tuple[np.ndarray | None, str | None]:
    """A COCO annotation's pixels: its uncompressed RLE, or its polygons filled.

    Returns ``(pixels, None)`` or ``(None, reason)`` for an annotation whose
    pixels cannot be read (runs that miss pixels, a polygon with an odd number
    of coordinates, compressed RLE). The caller counts and reports it once.
    """
    segmentation = raw.get("segmentation")
    try:
        if isinstance(segmentation, dict) and isinstance(segmentation.get("counts"), list):
            found = Mask.from_values(segmentation)
            if (found.height, found.width) != (height, width):
                return None, BAD_GEOMETRY
            return semantic.decode(found), None
        if isinstance(segmentation, list) and segmentation:
            rings = segmentation if isinstance(segmentation[0], list) else [segmentation]
            canvas = np.zeros((height, width), dtype=np.uint8)
            polygons = [
                np.asarray(r, dtype=np.float32).reshape(-1, 2).round().astype(np.int32) for r in rings
            ]
            cv2.fillPoly(canvas, [p for p in polygons if len(p) >= 3], 1)
            return canvas.astype(bool), None
    except (ValidationFailed, ValueError, TypeError) as exc:
        logger.debug("Skipped a malformed COCO mask %r: %s", label, exc)
        return None, BAD_GEOMETRY
    logger.debug("No pixels for a COCO %r (compressed RLE is not read)", label)
    return None, NO_GEOMETRY


def _import_label_maps(
    repo: ProjectRepository,
    source_dir: Path,
    matcher: NameMatcher,
    by_name: dict[str, ImageRecord],
    *,
    rejected: list[RejectedFile] | None = None,
) -> int:
    """Label PNGs, and COCO files whose masks are RLE or polygons, onto a semantic project.

    A PNG's index ``i`` names the class ``classes.json`` gives it, matched to
    the project's by name; without one, index ``i + 1`` is the project's
    ``classes[i]``. 0 and 255 are unlabelled.
    """
    classes = repo.classes()
    by_stem = {Path(name).stem: image for name, image in by_name.items()}
    names = _label_names(source_dir, rejected)
    pending: dict[int, list[Annotation]] = {}

    # A PNG index to the project's: its class by name, or by position without classes.json.
    lookup = np.zeros(256, dtype=np.uint16)
    index_labels = matcher.among((names or {}).values())
    for index in range(1, semantic.VOID):
        name = (
            names.get(index) if names is not None else (classes[index - 1] if index <= len(classes) else None)
        )
        label = index_labels.match(name) if name else None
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
        filename = str(path.relative_to(source_dir))
        try:
            parser = CocoAnnotationParser(str(path))
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the import
            _ignore_file(rejected, filename, file_error_reason(exc))
            continue
        counts: dict[str, int] = dict(parser.skip_counts)
        imported = 0
        labels = matcher.among(parser.categories.values())
        label_maps: dict[object, tuple[ImageRecord, np.ndarray]] = {}
        for coco_id, raw_entries in parser.annotations_by_image.items():
            file_name = parser.images_dict.get(coco_id)
            image = by_name.get(Path(file_name).name.lower()) if isinstance(file_name, str) else None
            for raw in raw_entries:
                label = labels.match(parser.categories.get(raw.get("category_id"), "unknown"))
                if not label:
                    _bump(counts, NO_CLASS)
                    continue
                if image is None:
                    _bump(counts, NO_MATCHING_IMAGE)
                    continue
                pixels, problem = _coco_masks(raw, label, image.height, image.width)
                if pixels is None:
                    _bump(counts, problem or NO_GEOMETRY)
                    continue
                entry = label_maps.get(coco_id)
                if entry is None:
                    label_map = np.zeros((image.height, image.width), dtype=np.uint16)
                    label_maps[coco_id] = (image, label_map)
                else:
                    label_map = entry[1]
                label_map[pixels & (label_map == 0)] = classes.index(label) + 1
                imported += 1
        for image, label_map in label_maps.values():
            if label_map.any():
                pending[image.image_id] = semantic.split(label_map, classes)
        _report_skips(
            rejected,
            filename,
            parser.total_annotations,
            counts,
            imported=imported,
            captions=parser.is_captions,
        )

    if pending:
        from visiofirm.services import runs

        run = runs.create_import_run(repo, pending, model="mask", source=source_dir.name)
        for image_id, masks in pending.items():
            repo.replace_annotations(image_id, masks, user_id=None, mark_reviewed=False, run_id=run.id)
    workflow.imported(repo, list(pending))
    logger.info("Imported label maps for %d images", len(pending))
    return len(pending)
