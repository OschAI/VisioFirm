"""Parsers for third-party annotation files (COCO JSON, YOLO config) and name matching.

A dataset can ship files that are not annotations for this project: COCO's
``captions_*.json`` beside its boxes, a YOLO ``data.yaml`` without names, a
malformed JSON file.  None of them stops an import: unusable entries are
counted with a reason and reported once per file.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Hashable, Iterable, Mapping, Sequence
from pathlib import Path

import yaml
from PIL import Image
from rapidfuzz.distance import Levenshtein

from visiofirm.domain import BBox, Polygon
from visiofirm.errors import ValidationFailed
from visiofirm.utils.class_names import assign, same_name, synonym

logger = logging.getLogger(__name__)

# Why an annotation entry or file was skipped. Short, because they are shown
# to people and grouped in one warning per file.
NO_CATEGORY = "no category_id"
NO_IMAGE_ID = "no image_id"
MALFORMED = "malformed annotation"
NO_GEOMETRY = "no geometry"
BAD_GEOMETRY = "bad geometry"
NO_CLASS = "no matching class"
NO_MATCHING_IMAGE = "image not in the project"


def is_valid_image(file_path):
    """Verify if the file is a valid image."""
    try:
        with Image.open(file_path) as img:
            img.verify()  # Verify image integrity
        return True
    except Exception as e:
        logger.error(f"Invalid image detected: {file_path}, error: {e}")
        return False


def load_json(path: str | Path) -> object:
    """Read a JSON file, raising ``ValueError`` with a readable reason on failure."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        raise ValueError(f"could not be read: {exc.strerror or exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"malformed JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})") from exc


def file_error_reason(exc: Exception) -> str:
    """A readable one-line reason for a file that could not be read as annotations."""
    text = " ".join(str(exc).split())
    return text or "could not be read"


def format_skip_counts(counts: Mapping[str, int]) -> str:
    """``no category_id: 25014, no geometry: 12``, in words a person reads."""
    return ", ".join(f"{reason}: {count}" for reason, count in counts.items() if count)


def describe_skip_counts(counts: Mapping[str, int], total: int, *, captions: bool = False) -> str:
    """One sentence for a person: how many entries were skipped and why."""
    skipped = sum(counts.values())
    entry = "entry" if skipped == 1 else "entries"
    if captions and {reason for reason, count in counts.items() if count} == {NO_CATEGORY}:
        return f"{skipped:,} caption {entry} skipped, no categories"
    breakdown = ", ".join(f"{reason}: {count:,}" for reason, count in counts.items() if count)
    if total and skipped >= total:
        return f"{skipped:,} {entry} skipped ({breakdown})"
    return f"{skipped:,} of {total:,} {entry} skipped ({breakdown})"


class CocoAnnotationParser:
    """Annotations of one COCO file, grouped by image.

    An annotation without a ``category_id`` (or a malformed one) is counted in
    ``skip_counts`` instead of aborting the whole file. A file that is not a
    COCO object at all raises ``ValueError`` with a readable reason.
    """

    def __init__(self, coco_json_path: str | Path) -> None:
        data = load_json(coco_json_path)
        if not isinstance(data, dict):
            raise ValueError("not a COCO file: expected a JSON object")
        if not any(key in data for key in ("images", "annotations", "categories")):
            raise ValueError("not a COCO file: no images, annotations or categories")
        for key in ("images", "annotations", "categories"):
            if key in data and not isinstance(data[key], list):
                raise ValueError(f"not a COCO file: {key} is not a list")

        self.coco_data: dict[str, object] = data
        self.categories: dict[object, str] = {
            category["id"]: str(category["name"])
            for category in data.get("categories", [])
            if isinstance(category, dict)
            and isinstance(category.get("id"), Hashable)
            and isinstance(category.get("name"), str)
        }
        self.images_dict: dict[object, str] = {
            image["id"]: image["file_name"]
            for image in data.get("images", [])
            if isinstance(image, dict)
            and isinstance(image.get("id"), Hashable)
            and isinstance(image.get("file_name"), str)
        }
        self.annotations_by_image: dict[object, list[dict[str, object]]] = {}
        self.skip_counts: dict[str, int] = {}
        self.total_annotations = 0
        raw_annotations = data.get("annotations", [])
        self.is_captions = not self.categories and any(
            isinstance(annotation, dict) and "caption" in annotation for annotation in raw_annotations
        )
        for annotation in raw_annotations:
            self.total_annotations += 1
            if not isinstance(annotation, dict):
                self._skip(MALFORMED)
                continue
            image_id = annotation.get("image_id")
            if image_id is None:
                self._skip(NO_IMAGE_ID)
                continue
            if not isinstance(image_id, Hashable):
                self._skip(MALFORMED)
                continue
            category_id = annotation.get("category_id")
            if category_id is None:
                self._skip(NO_CATEGORY)
                continue
            if not isinstance(category_id, Hashable):
                self._skip(MALFORMED)
                continue
            self.annotations_by_image.setdefault(image_id, []).append(annotation)
        logger.info("Initialized COCO parser for %s", coco_json_path)

    def _skip(self, reason: str) -> None:
        self.skip_counts[reason] = self.skip_counts.get(reason, 0) + 1

    def get_annotations_for_image(self, image_file_name: str) -> list[dict[str, object]]:
        for img_id, file_name in self.images_dict.items():
            if file_name == image_file_name:
                annotations = [
                    {
                        "category_name": self.categories.get(anno.get("category_id"), "unknown"),
                        "bbox": anno.get("bbox"),
                        "segmentation": anno.get("segmentation"),
                    }
                    for anno in self.annotations_by_image.get(img_id, [])
                ]
                if not annotations:
                    logger.info("No COCO annotations found for %s", image_file_name)
                return annotations
        logger.info("Image %s not found in COCO annotations", image_file_name)
        return []


def coco_box(raw: Mapping[str, object]) -> BBox | None:
    """The bbox of one COCO annotation, or None when it has none. Raises on a bad one."""
    bbox = raw.get("bbox")
    if not bbox:
        return None
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValidationFailed("Bounding box needs exactly 4 values")
    return BBox.from_sequence(bbox)


def coco_polygon(raw: Mapping[str, object]) -> Polygon | None:
    """The first polygon of one COCO annotation, or None when it has none. Raises on a bad one.

    A crowd's RLE mask (a dict) has no polygon; its bbox still serves box projects.
    """
    segmentation = raw.get("segmentation")
    if not segmentation or not isinstance(segmentation, list):
        return None
    first = segmentation[0]
    flat: object = first if isinstance(first, list) else segmentation
    if not isinstance(flat, (list, tuple)) or len(flat) < 6:
        return None
    return Polygon.from_flat(flat)


def coco_geometry_problem(raw: Mapping[str, object]) -> str | None:
    """None when a COCO annotation has a usable bbox, polygon, polyline or keypoints, else the skip reason."""
    usable = False
    malformed = False
    keypoints = raw.get("keypoints")
    if keypoints is not None:
        if (
            isinstance(keypoints, (list, tuple))
            and len(keypoints) >= 3
            and len(keypoints) % 3 == 0
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in keypoints)
        ):
            usable = True
        else:
            malformed = True
    for read in (coco_box, coco_polygon):
        try:
            if read(raw) is not None:
                usable = True
        except (TypeError, ValueError, ValidationFailed):
            malformed = True
    # A polyline is stored as an open segmentation ring: two points are valid.
    segmentation = raw.get("segmentation")
    if not usable and isinstance(segmentation, list) and segmentation:
        first = segmentation[0]
        flat: object = first if isinstance(first, list) else segmentation
        if (
            isinstance(flat, (list, tuple))
            and len(flat) >= 4
            and len(flat) % 2 == 0
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in flat)
        ):
            usable = True
    if usable:
        return None
    return BAD_GEOMETRY if malformed else NO_GEOMETRY


def load_yolo_names(path: str | Path) -> dict[int, str]:
    """The class names of a YOLO ``data.yaml``, by index.

    Raises ``ValueError`` with a readable reason when the file is not a mapping
    or lists no ``names``.
    """
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ValueError(f"could not be read: {exc.strerror or exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.MarkedYAMLError as exc:
        problem = exc.problem or "invalid YAML"
        mark = (
            f" (line {exc.problem_mark.line + 1}, column {exc.problem_mark.column + 1})"
            if exc.problem_mark
            else ""
        )
        raise ValueError(f"malformed YAML: {problem}{mark}") from exc
    except yaml.YAMLError as exc:
        raise ValueError(f"malformed YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("not a YOLO config: expected a mapping")
    names = data.get("names")
    if isinstance(names, list):
        result = {index: str(name) for index, name in enumerate(names)}
    elif isinstance(names, dict):
        result = {}
        for key, name in names.items():
            if isinstance(key, int) or (isinstance(key, str) and key.isdigit()):
                result[int(key)] = str(name)
    else:
        raise ValueError("the YOLO config has no class names (names)")
    if not result:
        raise ValueError("the YOLO config is missing class names (names)")
    return result


class YoloAnnotationParser:
    def __init__(self, yaml_path: str | Path, images_dir: str | Path | None = None) -> None:
        self.classes: dict[int, str] = load_yolo_names(yaml_path)
        self.images_dir = images_dir
        logger.info(
            "Initialized YOLO parser for %s%s",
            yaml_path,
            f" with images_dir={images_dir}" if images_dir else "",
        )

    def get_annotations_for_image(self, image_file_name: str) -> list[dict[str, object]]:
        txt_base = Path(image_file_name).with_suffix(".txt").name
        if not self.images_dir:
            logger.warning("No images_dir provided for YOLO; cannot locate %s without path", txt_base)
            return []
        txt_file = Path(self.images_dir) / txt_base
        if not txt_file.exists():
            logger.info("No YOLO annotations found for %s", image_file_name)
            return []
        try:
            lines = txt_file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as exc:
            logger.warning("Could not read YOLO labels %s: %s", txt_file, exc)
            return []
        annotations: list[dict[str, object]] = []
        for line in lines:
            parts = line.strip().split()
            if len(parts) < 5:
                logger.debug("Invalid YOLO annotation line in %s: %s", txt_file, line.strip())
                continue
            try:
                class_id = int(parts[0])
                if len(parts) == 5:
                    x_center, y_center, w, h = (float(value) for value in parts[1:5])
                    values = [x_center, y_center, w, h]
                elif len(parts) == 9:
                    values = [float(value) for value in parts[1:9]]
                elif (len(parts) - 1) % 2 == 0:
                    values = [float(value) for value in parts[1:]]
                else:
                    continue
            except ValueError:
                logger.debug("Invalid YOLO annotation line in %s: %s", txt_file, line.strip())
                continue
            class_name = self.classes.get(class_id)
            if class_name is None:
                continue
            if len(parts) == 5:
                annotations.append(
                    {
                        "category_name": class_name,
                        "bbox_norm": values,
                        "obbox": None,
                        "segmentation": None,
                    }
                )
            elif len(parts) == 9:
                annotations.append(
                    {
                        "category_name": class_name,
                        "bbox_norm": None,
                        "obbox": values,
                        "segmentation": None,
                    }
                )
            else:
                annotations.append(
                    {
                        "category_name": class_name,
                        "bbox_norm": None,
                        "obbox": None,
                        "segmentation": values,
                    }
                )
        return annotations


class NameMatcher:
    """Which of the project's classes a dataset's class is: by name, COCO or VOC synonym, or near spelling."""

    def __init__(self, project_classes: Iterable[str], similarity_threshold: float = 0.85) -> None:
        self.project_classes = [cls.strip() for cls in project_classes if cls.strip()]
        self.similarity_threshold = similarity_threshold
        self._assigned: dict[str, str] | None = None

    def among(self, names: Iterable[object]) -> NameMatcher:
        """This matcher for a file with these class names, no two of which become one class.

        A name that is only like a class's gives way to the one that is the class's own.
        """
        bound = NameMatcher(self.project_classes, self.similarity_threshold)
        bound._assigned = assign(
            (name.strip() for name in names if isinstance(name, str)),
            self.project_classes,
            (synonym, self._similar),
        )
        return bound

    def match(self, annotation_class: str | None) -> str | None:
        name = (annotation_class or "").strip()
        if not name:
            return None
        if self._assigned is not None:
            return self._assigned.get(name) or same_name(name, self.project_classes)
        return assign([name], self.project_classes, (synonym, self._similar)).get(name)

    def _similar(self, name: str, classes: Sequence[str]) -> str | None:
        best, best_similarity = None, 0.0
        for candidate in classes:
            distance = Levenshtein.distance(name.lower(), candidate.lower())
            similarity = 1.0 - distance / max(len(name), len(candidate))
            if similarity > best_similarity and similarity >= self.similarity_threshold:
                best, best_similarity = candidate, similarity
        return best
