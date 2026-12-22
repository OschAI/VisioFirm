"""Dataset export writers for image projects.

Reads through :class:`~visiofirm.db.repository.ProjectRepository` rather than
raw SQL against the pre-1.4 table names.  The previous implementation issued
``SELECT * FROM Annotations`` and indexed the result positionally -- ``row[5]``
was x, ``row[9]`` rotation, ``row[10]`` segmentation -- so any column reorder
silently corrupted every export.  Geometry now arrives as
:class:`~visiofirm.domain.Annotation`, which also means the oriented-box corner
maths lives in one place instead of being copy-pasted into four writers.
"""

from __future__ import annotations

import json
import logging
import math
import os
import random
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from typing import Any

import yaml
from PIL import Image, ImageDraw

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, ImageRecord, Polygon, SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.services import semantic

logger = logging.getLogger(__name__)

Splits = dict[str, list[str]]


# --------------------------------------------------------------------- shared


def split_images(images: Sequence[str], split_choices: Sequence[str], split_ratios: dict[str, int]) -> Splits:
    """Partition image paths into named splits by percentage."""
    if not split_choices:
        return {"train": list(images)}

    try:
        selected = [split_ratios[name] for name in split_choices]
    except KeyError as exc:
        raise ValidationFailed("Split ratio missing for a requested split", split=str(exc)) from exc
    if sum(selected) != 100:
        raise ValidationFailed("Split ratios must sum to 100", ratios=split_ratios)

    shuffled = list(images)
    random.shuffle(shuffled)

    boundaries, cumulative = [], 0
    for ratio in selected[:-1]:
        cumulative += ratio
        boundaries.append(int(len(shuffled) * cumulative / 100))

    indices = [0, *boundaries, len(shuffled)]
    return {name: shuffled[indices[i] : indices[i + 1]] for i, name in enumerate(split_choices)}


def _corners(annotation: Annotation) -> list[float]:
    """Flat ``[x0, y0, x1, y1, ...]`` corners of a rotated box, in pixels.

    Rotation is applied about the box centre, matching how the canvas draws it.
    """
    box = annotation.box
    if box is None:
        return []
    cx, cy = box.x + box.width / 2, box.y + box.height / 2
    angle = math.radians(annotation.rotation or 0.0)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    half_w, half_h = box.width / 2, box.height / 2

    flat: list[float] = []
    for dx, dy in ((-half_w, -half_h), (half_w, -half_h), (half_w, half_h), (-half_w, half_h)):
        flat.extend((dx * cos_a - dy * sin_a + cx, dx * sin_a + dy * cos_a + cy))
    return flat


def _bounds(flat: Sequence[float]) -> tuple[float, float, float, float]:
    """``(min_x, min_y, max_x, max_y)`` of a flat coordinate list."""
    xs, ys = flat[0::2], flat[1::2]
    return min(xs), min(ys), max(xs), max(ys)


def _outline(annotation: Annotation, setup_type: SetupType) -> list[float]:
    """Polygon outline for an annotation, whichever geometry it carries."""
    if setup_type is SetupType.ORIENTED_BOUNDING_BOX:
        return _corners(annotation)
    if annotation.polygon is not None:
        return list(annotation.polygon.points)
    return []


def _records(lookup: dict[str, ImageRecord], paths: Sequence[str]) -> list[ImageRecord]:
    found = []
    for path in paths:
        record = lookup.get(path)
        if record is None:
            logger.warning("Export skipping %s: not registered in the project", path)
            continue
        found.append(record)
    return found


@dataclass(frozen=True, slots=True)
class _Export:
    """Everything the writers read out of the database, resolved up front."""

    kind: SetupType
    splits: dict[str, list[ImageRecord]]
    annotations: dict[int, list[Annotation]]

    def of(self, record: ImageRecord) -> list[Annotation]:
        return self.annotations.get(record.image_id, [])

    def label(self, record: ImageRecord) -> str:
        """The class of a classified image; blank when it carries none."""
        found = self.of(record)
        return found[0].label if found else ""


def _context(repo: ProjectRepository, splits: Splits, *, settle: bool = True) -> _Export:
    """Resolve the splits to image rows and their annotations up front.

    Every writer walks each image of every split, and each annotation query
    takes a pooled connection of its own: asked per image, a 10 000-image
    export costs 10 000 round trips. With ``settle``, a semantic image's masks
    are settled into one per class, none overlapping, as its label map shows them.
    """
    lookup = repo.images_by_path()
    records = {name: _records(lookup, paths) for name, paths in splits.items()}
    identifiers = [record.image_id for split in records.values() for record in split]
    found = repo.annotations_by_image(identifiers)
    if settle and repo.setup_type.is_semantic:
        for record in (r for split in records.values() for r in split):
            found[record.image_id] = semantic.disjoint(
                found.get(record.image_id, []), record.height, record.width
            )
    return _Export(repo.setup_type, records, found)


def _add_image(zip_file: zipfile.ZipFile, arcname: str, path: str) -> None:
    try:
        with open(path, "rb") as handle:
            zip_file.writestr(arcname, handle.read())
    except OSError as exc:
        logger.warning("Could not add %s to the archive: %s", path, exc)


def _metadata(repo: ProjectRepository) -> dict[str, Any]:
    now = datetime.now()
    info = repo.info()
    return {
        "year": now.year,
        "Software": "VisioFirm",
        "contributor": "",
        "date_created": now.strftime("%Y-%m-%d"),
        "project_name": info.name,
        "project_description": info.description,
    }


# ---------------------------------------------------------------------- COCO


def generate_coco_export(repo: ProjectRepository, splits: Splits) -> BytesIO:
    """COCO detection/segmentation JSON, one file per split."""
    categories = repo.classes()
    category_ids = {name: index + 1 for index, name in enumerate(categories)}
    context = _context(repo, splits)
    kind = context.kind
    info = _metadata(repo)

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for split_name, records in context.splits.items():
            images_list, annotations_list, annotation_id = [], [], 1

            for record in records:
                _add_image(zip_file, f"images/{split_name}/{os.path.basename(record.path)}", record.path)
                images_list.append(
                    {
                        "id": record.image_id,
                        "file_name": os.path.basename(record.path),
                        "width": record.width,
                        "height": record.height,
                    }
                )

                for annotation in context.of(record):
                    entry: dict[str, Any] = {
                        "id": annotation_id,
                        "image_id": record.image_id,
                        "category_id": category_ids.get(annotation.label, 0),
                        "iscrowd": 0,
                        "area": 0,
                    }
                    if kind is SetupType.BOUNDING_BOX and annotation.box is not None:
                        entry["bbox"] = list(annotation.box.xywh)
                        entry["area"] = annotation.box.width * annotation.box.height
                    elif annotation.mask is not None and annotation.box is not None:
                        # COCO-Stuff's shape: one class's pixels as RLE.
                        entry["segmentation"] = annotation.mask.as_values()
                        entry["bbox"] = list(annotation.box.xywh)
                        entry["area"] = annotation.mask.area
                    else:
                        outline = _outline(annotation, kind)
                        if outline:
                            entry["segmentation"] = [outline]
                            min_x, min_y, max_x, max_y = _bounds(outline)
                            entry["bbox"] = [min_x, min_y, max_x - min_x, max_y - min_y]
                            entry["area"] = Polygon.from_flat(outline).area
                        elif annotation.box is not None:
                            entry["bbox"] = list(annotation.box.xywh)
                            entry["area"] = annotation.box.area
                    annotations_list.append(entry)
                    annotation_id += 1

            coco = {
                "info": info,
                "licenses": [
                    {"id": 1, "url": "https://creativecommons.org/licenses/by/4.0/", "name": "CC BY 4.0"}
                ],
                "images": images_list,
                "annotations": annotations_list,
                "categories": [{"id": index, "name": name} for name, index in category_ids.items()],
            }
            zip_file.writestr(f"annotations/instances_{split_name}.json", json.dumps(coco, indent=2))

    buffer.seek(0)
    return buffer


# ---------------------------------------------------------------------- YOLO


def generate_yolo_export(repo: ProjectRepository, splits: Splits) -> BytesIO:
    """YOLO label files plus a ``data.yaml`` describing the splits."""
    categories = repo.classes()
    category_ids = {name: index for index, name in enumerate(categories)}
    context = _context(repo, splits)
    kind = context.kind

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for split_name, records in context.splits.items():
            for record in records:
                _add_image(zip_file, f"{split_name}/images/{os.path.basename(record.path)}", record.path)

                lines = []
                for annotation in context.of(record):
                    class_id = category_ids.get(annotation.label)
                    if class_id is None:
                        continue

                    if kind is SetupType.BOUNDING_BOX and annotation.box is not None:
                        box = annotation.box
                        lines.append(
                            f"{class_id} {(box.x + box.width / 2) / record.width} "
                            f"{(box.y + box.height / 2) / record.height} "
                            f"{box.width / record.width} {box.height / record.height}"
                        )
                        continue

                    outline = _outline(annotation, kind)
                    if not outline:
                        continue
                    normalised = [
                        value / (record.width if index % 2 == 0 else record.height)
                        for index, value in enumerate(outline)
                    ]
                    lines.append(f"{class_id} " + " ".join(map(str, normalised)))

                stem = os.path.splitext(os.path.basename(record.path))[0]
                zip_file.writestr(f"{split_name}/labels/{stem}.txt", "\n".join(lines))

        zip_file.writestr(
            "data.yaml",
            yaml.dump(
                {
                    "names": categories,
                    "nc": len(categories),
                    "train": "train/images" if "train" in splits else "",
                    "val": "val/images" if "val" in splits else "",
                    "test": "test/images" if "test" in splits else "",
                    "VisioFirm": _metadata(repo),
                },
                default_flow_style=False,
            ),
        )

    buffer.seek(0)
    return buffer


# ---------------------------------------------------------------- Pascal VOC


def generate_pascal_voc_export(repo: ProjectRepository, splits: Splits) -> BytesIO:
    """Pascal VOC 2007 layout: JPEGImages, Annotations, ImageSets/Main."""
    context = _context(repo, splits)
    kind = context.kind
    project_name = repo.info().name

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for split_name, records in context.splits.items():
            listed = []

            for record in records:
                basename = os.path.basename(record.path)
                stem = os.path.splitext(basename)[0]
                listed.append(stem)
                _add_image(zip_file, f"VOC2007/JPEGImages/{basename}", record.path)

                objects = []
                for annotation in context.of(record):
                    if kind is SetupType.BOUNDING_BOX and annotation.box is not None:
                        x1, y1, x2, y2 = annotation.box.xyxy
                    else:
                        outline = _outline(annotation, kind)
                        if not outline:
                            continue
                        x1, y1, x2, y2 = _bounds(outline)
                    objects.append((annotation.label, x1, y1, x2, y2))

                xml = [
                    "<annotation>",
                    f"    <folder>{project_name}</folder>",
                    f"    <filename>{basename}</filename>",
                    "    <size>",
                    f"        <width>{record.width}</width>",
                    f"        <height>{record.height}</height>",
                    "        <depth>3</depth>",
                    "    </size>",
                ]
                for label, x1, y1, x2, y2 in objects:
                    xml += [
                        " <object>",
                        f"        <name>{label}</name>",
                        "        <bndbox>",
                        f"            <xmin>{x1}</xmin>",
                        f"            <ymin>{y1}</ymin>",
                        f"            <xmax>{x2}</xmax>",
                        f"            <ymax>{y2}</ymax>",
                        "        </bndbox>",
                        "    </object>",
                    ]
                xml.append("</annotation>")
                zip_file.writestr(f"VOC2007/Annotations/{stem}.xml", "\n".join(xml))

            zip_file.writestr(f"VOC2007/ImageSets/Main/{split_name}.txt", "\n".join(listed))

    buffer.seek(0)
    return buffer


# ----------------------------------------------------------------- CSV / TXT


def generate_classification_labels(
    repo: ProjectRepository, splits: Splits, output_format: str = "csv"
) -> BytesIO:
    """Per-image class labels as CSV, one-file-per-image TXT, or JSON."""
    if output_format not in {"csv", "txt", "json"}:
        raise ValidationFailed("Unsupported classification output format", format=output_format)

    context = _context(repo, splits)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for split_name, records in context.splits.items():
            if output_format == "csv":
                lines = ["image_id,image_name,class_name"]
                lines += [f"{r.image_id},{os.path.basename(r.path)},{context.label(r)}" for r in records]
                zip_file.writestr(f"annotation/{split_name}.csv", "\n".join(lines))
            elif output_format == "json":
                payload = [
                    {"image_id": r.image_id, "filename": os.path.basename(r.path), "class": context.label(r)}
                    for r in records
                ]
                zip_file.writestr(f"annotation/{split_name}.json", json.dumps(payload, indent=2))
            else:
                for record in records:
                    stem = os.path.splitext(os.path.basename(record.path))[0]
                    zip_file.writestr(f"{split_name}/labels/{stem}.txt", context.label(record))

            for record in records:
                _add_image(zip_file, f"{split_name}/images/{os.path.basename(record.path)}", record.path)

    buffer.seek(0)
    return buffer


def generate_csv_export(repo: ProjectRepository, splits: Splits) -> BytesIO:
    """One CSV per split; columns depend on the project's geometry."""
    context = _context(repo, splits)
    kind = context.kind
    if kind is SetupType.CLASSIFICATION:
        header = "image_id,image_name,class_name"
    elif kind is SetupType.ORIENTED_BOUNDING_BOX:
        header = "image_id,image_name,class_name,xc,yc,dx,dy,angle"
    else:
        header = "image_id,image_name,class_name,x,y,width,height"

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for split_name, records in context.splits.items():
            lines = [header]

            for record in records:
                name = os.path.basename(record.path)
                if kind is SetupType.CLASSIFICATION:
                    lines.append(f"{record.image_id},{name},{context.label(record)}")
                    continue

                for annotation in context.of(record):
                    if kind is SetupType.ORIENTED_BOUNDING_BOX:
                        box = annotation.box
                        if box is None:
                            continue
                        lines.append(
                            f"{record.image_id},{name},{annotation.label},"
                            f"{box.x + box.width / 2},{box.y + box.height / 2},"
                            f"{box.width},{box.height},{annotation.rotation or 0}"
                        )
                    elif annotation.box is not None:
                        box = annotation.box
                        lines.append(
                            f"{record.image_id},{name},{annotation.label},"
                            f"{box.x},{box.y},{box.width},{box.height}"
                        )
                    elif annotation.polygon is not None:
                        min_x, min_y, max_x, max_y = _bounds(annotation.polygon.points)
                        lines.append(
                            f"{record.image_id},{name},{annotation.label},"
                            f"{min_x},{min_y},{max_x - min_x},{max_y - min_y}"
                        )

            zip_file.writestr(f"annotation/{split_name}.csv", "\n".join(lines))
            for record in records:
                _add_image(zip_file, f"{split_name}/{os.path.basename(record.path)}", record.path)

    buffer.seek(0)
    return buffer


# ---------------------------------------------------------------------- mask


def generate_mask_export(repo: ProjectRepository, splits: Splits) -> BytesIO:
    """Binary PNG masks: annotated polygons white, background black."""
    context = _context(repo, splits)
    kind = context.kind

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for split_name, records in context.splits.items():
            for record in records:
                _add_image(zip_file, f"{split_name}/images/{os.path.basename(record.path)}", record.path)

                mask = Image.new("L", (record.width, record.height), 0)
                painter = ImageDraw.Draw(mask)
                drawn = 0
                for annotation in context.of(record):
                    outline = _outline(annotation, kind)
                    if len(outline) < 6:
                        continue
                    painter.polygon(list(zip(outline[0::2], outline[1::2])), fill=255)
                    drawn += 1

                if not drawn:
                    logger.debug(
                        "No fillable geometry for %s; mask stays empty", os.path.basename(record.path)
                    )

                encoded = BytesIO()
                mask.save(encoded, format="PNG")
                stem = os.path.splitext(os.path.basename(record.path))[0]
                zip_file.writestr(f"{split_name}/labels/{stem}.png", encoded.getvalue())

    buffer.seek(0)
    return buffer


def generate_label_map_export(repo: ProjectRepository, splits: Splits) -> BytesIO:
    """Semantic label maps, Pascal VOC style: one indexed PNG per image, and
    ``classes.json`` naming each index with its colour in the PNGs' palette."""
    classes = repo.classes()
    # Not settled first: drawing the label map settles the masks as it goes.
    context = _context(repo, splits, settle=False)
    colours = semantic.palette()
    names = ["unlabelled", *classes]

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        zip_file.writestr(
            "classes.json",
            json.dumps(
                [
                    {"id": index, "name": name, "color": colours[index * 3 : index * 3 + 3]}
                    for index, name in enumerate(names)
                ],
                indent=2,
            ),
        )
        for split_name, records in context.splits.items():
            for record in records:
                _add_image(zip_file, f"{split_name}/images/{os.path.basename(record.path)}", record.path)
                stem = os.path.splitext(os.path.basename(record.path))[0]
                zip_file.writestr(
                    f"{split_name}/labels/{stem}.png",
                    semantic.to_png(context.of(record), classes, record.height, record.width),
                )

    buffer.seek(0)
    return buffer
