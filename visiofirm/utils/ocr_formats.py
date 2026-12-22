"""OCR dataset exports and imports for the ``text_region`` annotation type.

Exports: COCO-Text v2, ICDAR 2013/2015, PAGE-XML, PaddleOCR detection and
recognition labels (with recognition crops), plain TXT per image, CSV and
JSONL. Imports: COCO-Text, ICDAR, PAGE-XML and PaddleOCR labels.

A region's transcription is ``###`` in every export when its legibility is
``illegible``; its metadata (language, script, legibility, granularity)
travels with it where the format has a place for it.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image
from pydantic import ValidationError

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, ImageRecord, Polygon
from visiofirm.errors import ValidationFailed
from visiofirm.fields import json_fault, readable_text
from visiofirm.schemas import TextMeta
from visiofirm.utils.export_text import xml_text
from visiofirm.utils.export_utils import _add_image, _context, _metadata, rotated_corners

logger = logging.getLogger(__name__)

DEFAULT_META: dict[str, Any] = {
    "language": "en",
    "script": "printed",
    "legibility": "legible",
    "granularity": "line",
}
ILLEGIBLE = "###"
PAGE_NS = "http://schema.primaresearch.org/PAGE/gts/pagecontent/2013-07-15"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"


def _meta(annotation: Annotation) -> dict[str, Any]:
    found = dict(DEFAULT_META)
    for key, value in annotation.meta.items():
        if value is not None:
            found[key] = value
    return found


def transcribed(annotation: Annotation) -> str:
    """The text an export writes: the transcription, or ``###`` when illegible."""
    if str(_meta(annotation).get("legibility")) == "illegible":
        return ILLEGIBLE
    return annotation.text or ""


def _one_line(text: str) -> str:
    """A transcription on one line, for line-oriented formats (tabs and newlines become spaces)."""
    return " ".join(str(text).replace("\t", " ").replace("\r", "\n").split("\n")).strip()


def _ordered(items: Iterable[Annotation]) -> list[Annotation]:
    def key(a: Annotation) -> tuple[bool, int, int]:
        return (a.reading_order is None, a.reading_order or 10**9, a.annotation_id or 0)

    return sorted(items, key=key)


def _corners(annotation: Annotation) -> list[float]:
    """Four corners (flat) of the region's outline; polygons keep their own points."""
    if annotation.polygon is not None:
        return list(annotation.polygon.points)
    if annotation.rotation:
        return rotated_corners(annotation)
    box = annotation.box
    if box is None:
        return []
    return [
        box.x,
        box.y,
        box.x + box.width,
        box.y,
        box.x + box.width,
        box.y + box.height,
        box.x,
        box.y + box.height,
    ]


def _quad(annotation: Annotation) -> list[float]:
    """Exactly four corners: a polygon's bounds, else the rotated or axis-aligned corners."""
    if annotation.polygon is not None:
        x, y, w, h = annotation.polygon.bbox.xywh
        return [x, y, x + w, y, x + w, y + h, x, y + h]
    corners = _corners(annotation)
    if len(corners) == 8:
        return corners
    box = annotation.box
    if box is None:
        return [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    return [
        box.x,
        box.y,
        box.x + box.width,
        box.y,
        box.x + box.width,
        box.y + box.height,
        box.x,
        box.y + box.height,
    ]


def _xywh(annotation: Annotation) -> list[float]:
    if annotation.polygon is not None:
        return list(annotation.polygon.bbox.xywh)
    if annotation.box is not None:
        if annotation.rotation:
            corners = _corners(annotation)
            xs, ys = corners[0::2], corners[1::2]
            return [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]
        return list(annotation.box.xywh)
    return [0.0, 0.0, 1.0, 1.0]


def _stem(record: ImageRecord) -> str:
    return Path(record.path).stem


def _confidence(annotation: Annotation) -> float | None:
    meta = _meta(annotation)
    value = meta.get("confidence")
    if isinstance(value, (int, float)):
        return round(float(value), 4)
    if annotation.confidence is not None:
        return round(annotation.confidence, 4)
    return None


# ------------------------------------------------------------- COCO-Text v2
def generate_coco_text_export(repo: ProjectRepository, splits: dict[str, list[ImageRecord]]) -> BytesIO:
    """COCO-Text v2 JSON, one file per split, with the images."""
    context = _context(repo, splits)
    info = _metadata(repo)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for split_name, records in context.splits.items():
            images_list, annotations_list = [], []
            names: list[str] = []
            for record in records:
                _add_image(archive, f"images/{split_name}/{os.path.basename(record.path)}", record.path)
                images_list.append(
                    {
                        "id": record.image_id,
                        "file_name": os.path.basename(record.path),
                        "width": record.width,
                        "height": record.height,
                    }
                )
                for annotation in _ordered(context.of(record)):
                    if annotation.label and annotation.label not in names:
                        names.append(annotation.label)
            if not names:
                names = ["text"]
            category_ids = {name: index + 1 for index, name in enumerate(names)}
            annotation_id = 1
            for record in records:
                for annotation in _ordered(context.of(record)):
                    meta = _meta(annotation)
                    box = _xywh(annotation)
                    corners = _corners(annotation)
                    annotations_list.append(
                        {
                            "id": annotation_id,
                            "image_id": record.image_id,
                            "category_id": category_ids.get(annotation.label, category_ids[names[0]]),
                            "bbox": box,
                            "area": Polygon.from_flat(corners).area if corners else box[2] * box[3],
                            "iscrowd": 0,
                            "utf8_string": transcribed(annotation),
                            "legibility": meta.get("legibility", "legible"),
                            "language": meta.get("language", "en"),
                            "script": meta.get("script", "printed"),
                            "granularity": meta.get("granularity", "line"),
                            "polygon": corners,
                            **(
                                {"reading_order": annotation.reading_order}
                                if annotation.reading_order is not None
                                else {}
                            ),
                            **(
                                {"confidence": annotation.confidence}
                                if annotation.confidence is not None
                                else {}
                            ),
                        }
                    )
                    annotation_id += 1
            document = {
                "info": info,
                "images": images_list,
                "annotations": annotations_list,
                "categories": [{"id": index, "name": name} for name, index in category_ids.items()],
            }
            archive.writestr(f"annotations/coco_text_{split_name}.json", json.dumps(document, indent=2))
    buffer.seek(0)
    return buffer


# ------------------------------------------------------------------- ICDAR
def _icdar_archive(
    repo: ProjectRepository, splits: dict[str, list[ImageRecord]], *, commas: bool = False
) -> BytesIO:
    """CVAT's ICDAR layout: images and `<image stem>.txt` beside them, one region per line."""
    context = _context(repo, splits)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for split_name, records in context.splits.items():
            for record in records:
                name = os.path.basename(record.path)
                _add_image(archive, f"{split_name}/{name}", record.path)
                lines = []
                for annotation in _ordered(context.of(record)):
                    corners = _quad(annotation)
                    text = _one_line(transcribed(annotation))
                    if commas:
                        lines.append(",".join(f"{v:.2f}" for v in corners) + f",{text}")
                    else:
                        lines.append(" ".join(f"{v:.2f}" for v in corners) + f" {text}")
                archive.writestr(f"{split_name}/{_stem(record)}.txt", "\n".join(lines))
    buffer.seek(0)
    return buffer


def generate_icdar_2013_export(repo: ProjectRepository, splits: dict[str, list[ImageRecord]]) -> BytesIO:
    """ICDAR 2013 localisation and word recognition layout."""
    return _icdar_archive(repo, splits)


def generate_icdar_2015_export(repo: ProjectRepository, splits: dict[str, list[ImageRecord]]) -> BytesIO:
    """ICDAR 2015 incidental scene text layout (comma-separated quadrilaterals, text last)."""
    return _icdar_archive(repo, splits, commas=True)


# ---------------------------------------------------------------- PAGE-XML
def _page_xml(record: ImageRecord, annotations: Sequence[Annotation]) -> bytes:
    ordered = _ordered(annotations)
    root = ET.Element(
        "PcGts",
        {
            "xmlns": PAGE_NS,
            "xmlns:xsi": XSI_NS,
            "xsi:schemaLocation": f"{PAGE_NS} pagecontent.xsd",
        },
    )
    metadata = ET.SubElement(root, "Metadata")
    ET.SubElement(metadata, "Creator").text = "VisioFirm"
    page = ET.SubElement(
        root,
        "Page",
        {
            "imageFilename": os.path.basename(record.path),
            "imageWidth": str(record.width),
            "imageHeight": str(record.height),
        },
    )
    indexed = [(index, a) for index, a in enumerate(ordered) if a.reading_order is not None]
    if indexed:
        order = ET.SubElement(page, "ReadingOrder")
        group = ET.SubElement(order, "OrderedGroup", {"id": "ro1"})
        for position, (index, annotation) in enumerate(indexed):
            ET.SubElement(
                group,
                "RegionRefIndexed",
                {"index": str(position), "regionRef": f"r{annotation.annotation_id or index}"},
            )
    for position, annotation in enumerate(ordered):
        meta = _meta(annotation)
        region_id = f"r{annotation.annotation_id or position}"
        custom = f"readingOrder {{index:{position};}}"
        if meta.get("language"):
            custom += f" language {meta['language']};"
        if meta.get("script"):
            custom += f" script {meta['script']};"
        if meta.get("legibility"):
            custom += f" legibility {meta['legibility']};"
        if meta.get("granularity"):
            custom += f" granularity {meta['granularity']};"
        if annotation.label:
            custom += f" label {annotation.label};"
        region = ET.SubElement(page, "TextRegion", {"id": region_id, "custom": custom})
        points = _corners(annotation)
        coords_text = " ".join(f"{points[i]:.2f},{points[i + 1]:.2f}" for i in range(0, len(points) - 1, 2))
        ET.SubElement(region, "Coords", {"points": coords_text})
        text = transcribed(annotation)
        if meta.get("granularity") in ("word", "line"):
            line = ET.SubElement(region, "TextLine", {"id": f"{region_id}_l1"})
            ET.SubElement(line, "Coords", {"points": coords_text})
            equiv = ET.SubElement(line, "TextEquiv")
            ET.SubElement(equiv, "Unicode").text = text
        else:
            equiv = ET.SubElement(region, "TextEquiv")
            ET.SubElement(equiv, "Unicode").text = text
    ET.indent(root)
    document = xml_text(ET.tostring(root, encoding="unicode"))
    return f"<?xml version='1.0' encoding='utf-8'?>\n{document}".encode()


def generate_page_xml_export(repo: ProjectRepository, splits: dict[str, list[ImageRecord]]) -> BytesIO:
    """PAGE-XML with TextRegion, TextLine, Coords, TextEquiv/Unicode and ReadingOrder."""
    context = _context(repo, splits)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for split_name, records in context.splits.items():
            for record in records:
                name = os.path.basename(record.path)
                _add_image(archive, f"{split_name}/{name}", record.path)
                archive.writestr(f"{split_name}/{_stem(record)}.xml", _page_xml(record, context.of(record)))
    buffer.seek(0)
    return buffer


# --------------------------------------------------------------- PaddleOCR
def generate_paddleocr_export(repo: ProjectRepository, splits: dict[str, list[ImageRecord]]) -> BytesIO:
    """PaddleOCR detection and recognition label files; recognition crops in the zip."""
    context = _context(repo, splits)
    buffer = BytesIO()
    det_lines: list[str] = []
    rec_lines: list[str] = []
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for split_name, records in context.splits.items():
            for record in records:
                name = os.path.basename(record.path)
                image_path = f"det/images/{split_name}/{name}"
                _add_image(archive, image_path, record.path)
                annotations = _ordered(context.of(record))
                entries = []
                for annotation in annotations:
                    points = _quad(annotation)
                    entries.append(
                        {
                            "transcription": transcribed(annotation),
                            "points": [[points[i], points[i + 1]] for i in range(0, 8, 2)],
                        }
                    )
                det_lines.append(image_path + "\t" + json.dumps(entries, ensure_ascii=False))

                try:
                    with Image.open(record.path) as opened:
                        picture = opened.convert("RGB")
                except OSError:
                    picture = None
                for index, annotation in enumerate(annotations, start=1):
                    if picture is None:
                        break
                    x, y, w, h = _xywh(annotation)
                    left, top = max(0, int(x)), max(0, int(y))
                    right = min(picture.width, int(x + w))
                    bottom = min(picture.height, int(y + h))
                    if right <= left or bottom <= top:
                        continue
                    crop = picture.crop((left, top, right, bottom))
                    crop_path = f"rec/crops/{split_name}/{_stem(record)}_{index}.jpg"
                    sink = io.BytesIO()
                    crop.save(sink, format="JPEG", quality=95)
                    archive.writestr(crop_path, sink.getvalue())
                    rec_lines.append(f"{crop_path}\t{_one_line(transcribed(annotation))}")
        archive.writestr("det/det_gt.txt", "\n".join(det_lines) + ("\n" if det_lines else ""))
        archive.writestr("rec/rec_gt.txt", "\n".join(rec_lines) + ("\n" if rec_lines else ""))
    buffer.seek(0)
    return buffer


# ---------------------------------------------------------------- TXT / CSV
def generate_txt_export(repo: ProjectRepository, splits: dict[str, list[ImageRecord]]) -> BytesIO:
    """One plain text file per image, its lines in reading order."""
    context = _context(repo, splits)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for split_name, records in context.splits.items():
            for record in records:
                lines = [transcribed(a) for a in _ordered(context.of(record))]
                archive.writestr(
                    f"{split_name}/{_stem(record)}.txt", "\n".join(lines) + ("\n" if lines else "")
                )
    buffer.seek(0)
    return buffer


def _record_row(split: str, record: ImageRecord, annotation: Annotation) -> dict[str, object]:
    meta = _meta(annotation)
    box = _xywh(annotation)
    return {
        "split": split,
        "image": os.path.basename(record.path),
        "annotation_id": annotation.annotation_id,
        "label": annotation.label,
        "text": transcribed(annotation),
        "language": meta.get("language", "en"),
        "script": meta.get("script", "printed"),
        "legibility": meta.get("legibility", "legible"),
        "granularity": meta.get("granularity", "line"),
        "reading_order": annotation.reading_order,
        "confidence": _confidence(annotation),
        "x": round(box[0], 2),
        "y": round(box[1], 2),
        "width": round(box[2], 2),
        "height": round(box[3], 2),
        "rotation": annotation.rotation,
        "polygon": _corners(annotation),
    }


CSV_COLUMNS = [
    "split",
    "image",
    "annotation_id",
    "label",
    "text",
    "language",
    "script",
    "legibility",
    "granularity",
    "reading_order",
    "confidence",
    "x",
    "y",
    "width",
    "height",
    "rotation",
]


def generate_ocr_csv_export(repo: ProjectRepository, splits: dict[str, list[ImageRecord]]) -> BytesIO:
    """CSV of every text region, one row per region and split."""
    context = _context(repo, splits)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for split_name, records in context.splits.items():
            text = io.StringIO()
            writer = csv.DictWriter(text, fieldnames=CSV_COLUMNS, extrasaction="ignore", lineterminator="\n")
            writer.writeheader()
            for record in records:
                for annotation in _ordered(context.of(record)):
                    writer.writerow(_record_row(split_name, record, annotation))
            archive.writestr(f"annotations/ocr_{split_name}.csv", text.getvalue())
    buffer.seek(0)
    return buffer


def generate_ocr_jsonl_export(repo: ProjectRepository, splits: dict[str, list[ImageRecord]]) -> BytesIO:
    """JSON Lines of every text region."""
    context = _context(repo, splits)
    buffer = BytesIO()
    lines: list[str] = []
    for split_name, records in context.splits.items():
        for record in records:
            for annotation in _ordered(context.of(record)):
                lines.append(json.dumps(_record_row(split_name, record, annotation), ensure_ascii=False))
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("ocr.jsonl", "\n".join(lines) + ("\n" if lines else ""))
    buffer.seek(0)
    return buffer


# ------------------------------------------------------------------- import
TEXT_META_FIELDS = ("language", "script", "legibility", "granularity", "confidence")


def _meta_json(values: Mapping[str, object]) -> str:
    """Validated text metadata JSON: unknown keys are dropped, bad values fall back to defaults."""
    found = dict(DEFAULT_META)
    found.update({k: v for k, v in values.items() if k in TEXT_META_FIELDS and v is not None})
    try:
        meta = TextMeta.model_validate(found)
    except ValidationError:
        meta = TextMeta()
    return json.dumps(meta.model_dump(mode="json"), sort_keys=True)


def _make_annotation(
    label: str,
    *,
    bbox: tuple[float, float, float, float] | None = None,
    polygon: Sequence[float] | None = None,
    rotation: float = 0.0,
    text: str,
    reading_order: int | None = None,
    meta: Mapping[str, object] | None = None,
) -> Annotation | None:
    meta_values = {k: v for k, v in (meta or {}).items() if k in TEXT_META_FIELDS}
    if text == ILLEGIBLE:
        meta_values["legibility"] = "illegible"
    if reading_order is None or reading_order < 1:
        reading_order = None
    try:
        if polygon is not None:
            return Annotation(
                label=label,
                kind=AnnotationKind.POLYGON,
                polygon=Polygon.from_flat(polygon),
                text=text,
                reading_order=reading_order,
                text_meta=_meta_json(meta_values),
            )
        if bbox is None:
            return None
        box = BBox.from_sequence(bbox)
        kind = AnnotationKind.OBBOX if abs(rotation) > 1e-9 else AnnotationKind.RECT
        return Annotation(
            label=label,
            kind=kind,
            box=box,
            rotation=rotation,
            text=text,
            reading_order=reading_order,
            text_meta=_meta_json(meta_values),
        )
    except ValidationFailed:
        return None


def _label_for(matcher: Any, project_classes: list[str], raw: object) -> str | None:
    if not project_classes:
        return "text"
    if isinstance(raw, str) and raw.strip():
        return matcher.match(raw.strip()) or matcher.match("text") or "text"
    return matcher.match("text") or "text"


def _quad_to_shape(
    points: Sequence[tuple[float, float]],
) -> tuple[tuple[float, float, float, float] | None, list[float] | None, float]:
    """An axis-aligned quad is stored as a box; anything else as a polygon."""
    if len(points) == 4:
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
        corners = {(round(x, 1), round(y, 1)) for x, y in points}
        axis = {
            (round(minx, 1), round(miny, 1)),
            (round(maxx, 1), round(miny, 1)),
            (round(maxx, 1), round(maxy, 1)),
            (round(minx, 1), round(maxy, 1)),
        }
        if corners == axis:
            return (minx, miny, max(1e-3, maxx - minx), max(1e-3, maxy - miny)), None, 0.0
        return None, [v for p in points for v in p], 0.0
    if len(points) >= 3:
        return None, [v for p in points for v in p], 0.0
    return None, None, 0.0


def _import_coco_text(
    document: object, by_name: dict[str, ImageRecord], matcher: Any, project_classes: list[str]
) -> tuple[dict[int, list[Annotation]], int, int]:
    """Parse one COCO-Text JSON; returns (by image id, imported, skipped)."""
    if not isinstance(document, dict) or not isinstance(document.get("annotations"), list):
        raise ValueError("not a COCO-Text file: no annotations list")
    images = {item.get("id"): item for item in document.get("images", []) if isinstance(item, dict)}
    categories = {
        item.get("id"): item.get("name") for item in document.get("categories", []) if isinstance(item, dict)
    }
    pending: dict[int, list[Annotation]] = {}
    imported = skipped = 0
    order_per_image: dict[int, int] = {}
    used_orders: dict[int, set[int]] = {}
    for raw in document.get("annotations", []):
        if not isinstance(raw, dict):
            skipped += 1
            continue
        text = raw.get("utf8_string", raw.get("text"))
        if text is None and "bbox" not in raw and "polygon" not in raw:
            skipped += 1
            continue
        image_meta = images.get(raw.get("image_id"))
        file_name = image_meta.get("file_name") if isinstance(image_meta, dict) else raw.get("file_name")
        record = by_name.get(Path(str(file_name)).name) if file_name else None
        if record is None:
            skipped += 1
            continue
        label = _label_for(matcher, project_classes, categories.get(raw.get("category_id")))
        if label is None:
            skipped += 1
            continue
        bbox: tuple[float, float, float, float] | None = None
        polygon: list[float] | None = None
        raw_bbox = raw.get("bbox")
        if isinstance(raw_bbox, (list, tuple)) and len(raw_bbox) == 4:
            try:
                bbox = tuple(float(v) for v in raw_bbox)  # type: ignore[assignment]
            except (TypeError, ValueError):
                bbox = None
        raw_poly = raw.get("polygon", raw.get("segmentation"))
        if isinstance(raw_poly, list) and raw_poly:
            first = raw_poly[0]
            # [[x, y], [x, y], ...] or [[x1, y1, ...]] or flat [x1, y1, ...]
            if isinstance(first, (list, tuple)) and first and isinstance(first[0], (list, tuple)):
                try:
                    polygon = [float(c) for pair in first for c in pair[:2]]
                except (TypeError, ValueError):
                    polygon = None
            else:
                flat = first if isinstance(first, (list, tuple)) else raw_poly
                if isinstance(flat, (list, tuple)) and len(flat) >= 6:
                    try:
                        polygon = [float(v) for v in flat]
                    except (TypeError, ValueError):
                        polygon = None
                elif all(isinstance(pair, (list, tuple)) and len(pair) >= 2 for pair in raw_poly):
                    try:
                        polygon = [float(c) for pair in raw_poly for c in pair[:2]]
                    except (TypeError, ValueError):
                        polygon = None
        if polygon is not None:
            # An axis-aligned rectangle's exported corners are just its box;
            # anything else (a turned box, a polygon) keeps its outline.
            points = list(zip(polygon[0::2], polygon[1::2], strict=False))
            shaped_box, shaped_poly, _ = _quad_to_shape(points)
            if shaped_box is not None:
                bbox, polygon = shaped_box, None
            elif shaped_poly is not None:
                bbox, polygon = None, shaped_poly
            elif bbox is None:
                xs, ys = polygon[0::2], polygon[1::2]
                bbox = (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
                polygon = None
            else:
                polygon = None
        if polygon is None and bbox is None:
            skipped += 1
            continue
        used = used_orders.setdefault(record.image_id, set())
        order = raw.get("reading_order")
        if not isinstance(order, int) or order < 1 or order in used:
            next_order = order_per_image.get(record.image_id, 0) + 1
            while next_order in used:
                next_order += 1
            order_per_image[record.image_id] = next_order
            order = next_order
        else:
            order_per_image[record.image_id] = max(order_per_image.get(record.image_id, 0), order)
        used.add(order)
        meta: dict[str, object] = {}
        for key in ("language", "script", "legibility", "granularity"):
            if raw.get(key) is not None:
                meta[key] = raw[key]
        annotation = _make_annotation(
            label,
            bbox=bbox,
            polygon=polygon,
            text=str(text) if text is not None else "",
            reading_order=order,
            meta=meta,
        )
        if annotation is None:
            skipped += 1
            continue
        pending.setdefault(record.image_id, []).append(annotation)
        imported += 1
    return pending, imported, skipped


def _import_page_xml(
    source: Path, by_stem: dict[str, ImageRecord], matcher: Any, project_classes: list[str]
) -> tuple[dict[int, list[Annotation]], int, int]:
    tree = ET.parse(source)
    root = tree.getroot()

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    if local(root.tag) != "PcGts":
        raise ValueError(f"not a PAGE-XML file: root element is <{local(root.tag)}>")
    page = next((node for node in root.iter() if local(node.tag) == "Page"), root)
    filename = page.attrib.get("imageFilename", "") or source.stem
    record = by_stem.get(Path(filename).stem.lower())
    if record is None:
        return {}, 0, 1
    refs: dict[str, int] = {}
    for node in page.iter():
        if local(node.tag) == "RegionRefIndexed":
            try:
                refs[node.attrib.get("regionRef", "")] = int(node.attrib.get("index", "0")) + 1
            except ValueError:
                continue
    pending: list[Annotation] = []
    skipped = 0
    order = 0
    for node in list(page.iter()):
        if local(node.tag) != "TextRegion":
            continue
        region_id = node.attrib.get("id", "")
        coords = next((c for c in node.iter() if local(c.tag) == "Coords"), None)
        if coords is None:
            skipped += 1
            continue
        points: list[tuple[float, float]] = []
        for pair in coords.attrib.get("points", "").split():
            if "," in pair:
                try:
                    x, y = pair.split(",", 1)
                    points.append((float(x), float(y)))
                except ValueError:
                    continue
        bbox, polygon, rotation = _quad_to_shape(points)

        def direct_text(parent: ET.Element) -> str:
            for child in parent:
                if local(child.tag) == "TextEquiv":
                    for item in child:
                        if local(item.tag) == "Unicode" and (item.text or "").strip():
                            return item.text or ""
            return ""

        text = direct_text(node)
        if not text:
            line_texts: list[str] = []
            for line in node.iter():
                if local(line.tag) != "TextLine":
                    continue
                found = direct_text(line)
                if not found:
                    words = [direct_text(word) for word in line.iter() if local(word.tag) == "Word"]
                    found = " ".join(word.strip() for word in words if word and word.strip())
                if found:
                    line_texts.append(found)
            if line_texts:
                text = "\n".join(line_texts)
        if not text:
            words = [direct_text(word) for word in node.iter() if local(word.tag) == "Word"]
            text = " ".join(word.strip() for word in words if word and word.strip())
        if not text:
            text_node = next(
                (u for u in node.iter() if local(u.tag) == "Unicode" and (u.text or "").strip()), None
            )
            text = (text_node.text or "") if text_node is not None else ""
        custom = node.attrib.get("custom", "")
        meta: dict[str, object] = {}
        # custom is "key value;" pairs: parse the ones VisioFirm writes.
        for chunk in custom.split(";"):
            bits = chunk.strip().split(None, 1)
            if len(bits) == 2 and bits[0] in ("language", "legibility", "script", "granularity", "label"):
                meta[bits[0]] = bits[1].strip()
        has_line = any(local(c.tag) == "TextLine" for c in node)
        meta.setdefault("granularity", "line" if has_line else "block")
        label = _label_for(matcher, project_classes, meta.get("label"))
        if label is None:
            label = "text"
        reading_order = refs.get(region_id)
        if reading_order is None:
            order += 1
            reading_order = order
        annotation = _make_annotation(
            label,
            bbox=bbox,
            polygon=polygon,
            rotation=rotation,
            text=text,
            reading_order=reading_order,
            meta=meta,
        )
        if annotation is None:
            skipped += 1
            continue
        pending.append(annotation)
    return ({record.image_id: pending} if pending else {}), len(pending), skipped


def _parse_quad_line(line: str) -> tuple[list[tuple[float, float]] | None, str]:
    """An ICDAR/PaddleOCR line: eight quadrilateral coordinates, or four for a box, then the text.

    ICDAR 2015 separates the eight coordinates and the transcription with commas;
    ICDAR 2013 uses spaces.
    """
    stripped = line.strip()
    if stripped.count(",") >= 8:
        parts = stripped.split(",", 8)
        try:
            coords = [float(v.strip()) for v in parts[:8]]
        except ValueError:
            pass
        else:
            return [(coords[i], coords[i + 1]) for i in range(0, 8, 2)], parts[8].strip()
    bits = stripped.split(None, 8)
    if len(bits) >= 8:
        try:
            coords = [float(v) for v in bits[:8]]
            return [(coords[i], coords[i + 1]) for i in range(0, 8, 2)], bits[8].strip() if len(
                bits
            ) > 8 else ""
        except ValueError:
            pass
    bits = stripped.split(None, 4)
    if len(bits) >= 4:
        try:
            coords = [float(v) for v in bits[:4]]
            return [
                (coords[0], coords[1]),
                (coords[2], coords[1]),
                (coords[2], coords[3]),
                (coords[0], coords[3]),
            ], bits[4].strip() if len(bits) > 4 else ""
        except ValueError:
            return None, ""
    return None, ""


def _import_paddle_det(
    source: Path, by_name: dict[str, ImageRecord], matcher: Any, project_classes: list[str]
) -> tuple[dict[int, list[Annotation]], int, int]:
    """PaddleOCR ``det_gt.txt``: ``path<TAB>[{"transcription", "points"}]`` lines."""
    pending: dict[int, list[Annotation]] = {}
    imported = skipped = 0
    label = _label_for(matcher, project_classes, None) or "text"
    order: dict[int, int] = {}
    for line in source.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip() or "\t" not in line:
            continue
        path_part, json_part = line.split("\t", 1)
        record = by_name.get(Path(path_part.replace("\\", "/")).name)
        if record is None:
            skipped += 1
            continue
        try:
            entries = json.loads(json_part)
        except json.JSONDecodeError:
            skipped += 1
            continue
        if isinstance(entries, dict):
            entries = [entries]
        if not isinstance(entries, list):
            skipped += 1
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                skipped += 1
                continue
            points = entry.get("points")
            if not isinstance(points, list):
                skipped += 1
                continue
            try:
                pairs = [
                    (float(p[0]), float(p[1])) for p in points if isinstance(p, (list, tuple)) and len(p) >= 2
                ]
            except (TypeError, ValueError):
                skipped += 1
                continue
            bbox, polygon, rotation = _quad_to_shape(pairs)
            order[record.image_id] = order.get(record.image_id, 0) + 1
            annotation = _make_annotation(
                label,
                bbox=bbox,
                polygon=polygon,
                rotation=rotation,
                text=str(entry.get("transcription", entry.get("text", ""))),
                reading_order=order[record.image_id],
            )
            if annotation is None:
                skipped += 1
                continue
            pending.setdefault(record.image_id, []).append(annotation)
            imported += 1
    return pending, imported, skipped


def _import_icdar_txt(
    source: Path, record: ImageRecord, matcher: Any, project_classes: list[str]
) -> tuple[list[Annotation], int, int]:
    label = _label_for(matcher, project_classes, None) or "text"
    found: list[Annotation] = []
    skipped = 0
    for line in source.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        points, text = _parse_quad_line(line)
        if points is None:
            skipped += 1
            continue
        bbox, polygon, rotation = _quad_to_shape(points)
        annotation = _make_annotation(
            label,
            bbox=bbox,
            polygon=polygon,
            rotation=rotation,
            text=text,
            reading_order=len(found) + 1,
        )
        if annotation is None:
            skipped += 1
            continue
        found.append(annotation)
    return found, len(found), skipped


def import_ocr_annotations(
    repo: ProjectRepository,
    source_dir: str | Path,
    *,
    matcher: Any,
    rejected: list[Any] | None = None,
) -> int:
    """Attach COCO-Text, ICDAR, PAGE-XML and PaddleOCR labels to matching images.

    Returns the number of images that received annotations. Unreadable files
    are skipped with one warning each and reported in ``rejected`` when given.
    """
    from visiofirm.services import workflow
    from visiofirm.services.importing import _bump, _ignore_file, _report_left_out, _report_skips
    from visiofirm.utils.file_utils import MALFORMED, NO_MATCHING_IMAGE, load_json

    project_classes = repo.classes()
    source = Path(source_dir)
    by_name = {Path(image.path).name: image for image in repo.images()}
    by_stem = {Path(name).stem.lower(): image for name, image in by_name.items()}
    if not by_name:
        return 0
    pending: dict[int, list[Annotation]] = {}

    def collect(filename: str, found: Mapping[int, list[Annotation]]) -> None:
        left_out: dict[str, int] = {}
        for image_id, items in found.items():
            for item in items:
                if fault := json_fault(item.text):
                    _bump(left_out, f"text {fault}")
                    item = replace(item, text=readable_text(item.text or ""))
                pending.setdefault(image_id, []).append(item)
        _report_left_out(rejected, filename, left_out)

    for path in sorted(p for p in source.rglob("*") if p.is_file()):
        relative = str(path.relative_to(source))
        suffix = path.suffix.lower()
        parts = {part.lower() for part in path.relative_to(source).parts[:-1]}
        if suffix == ".json":
            try:
                document = load_json(path)
            except ValueError as exc:
                _ignore_file(rejected, relative, str(exc))
                continue
            annotations_list = document.get("annotations") if isinstance(document, dict) else None
            looks_ocr = isinstance(annotations_list, list) and any(
                isinstance(a, dict)
                and any(k in a for k in ("utf8_string", "text", "polygon", "reading_order"))
                for a in annotations_list
            )
            if not looks_ocr:
                _ignore_file(rejected, relative, "not a COCO-Text file")
                continue
            try:
                found, imported, skipped = _import_coco_text(document, by_name, matcher, project_classes)
            except ValueError as exc:
                _ignore_file(rejected, relative, str(exc))
                continue
            counts = {MALFORMED: skipped} if skipped else {}
            if imported:
                collect(relative, found)
            _report_skips(rejected, relative, imported + skipped, counts, imported=imported)
            continue
        if suffix == ".xml":
            try:
                found, imported, skipped = _import_page_xml(path, by_stem, matcher, project_classes)
            except (ET.ParseError, OSError, ValueError) as exc:
                _ignore_file(rejected, relative, f"not a PAGE-XML file: {exc}")
                continue
            if imported == 0:
                _report_skips(rejected, relative, skipped, {NO_MATCHING_IMAGE: skipped}, imported=0)
                continue
            collect(relative, found)
            continue
        if suffix == ".txt":
            if path.name == "rec_gt.txt" or "rec" in parts:
                continue
            if path.name == "det_gt.txt" or ("det" in parts and path.name.endswith("_gt.txt")):
                try:
                    found, imported, skipped = _import_paddle_det(path, by_name, matcher, project_classes)
                except OSError as exc:
                    _ignore_file(rejected, relative, f"could not be read: {exc.strerror or exc}")
                    continue
                if imported:
                    collect(relative, found)
                if skipped:
                    counts = {NO_MATCHING_IMAGE if imported == 0 else MALFORMED: skipped}
                    _report_skips(rejected, relative, imported + skipped, counts, imported=imported)
                continue
            record = by_stem.get(path.stem.lower())
            if record is None:
                continue
            try:
                found, imported, skipped = _import_icdar_txt(path, record, matcher, project_classes)
            except OSError as exc:
                _ignore_file(rejected, relative, f"could not be read: {exc.strerror or exc}")
                continue
            if imported:
                collect(relative, {record.image_id: found})
            if skipped:
                _report_skips(rejected, relative, imported + skipped, {MALFORMED: skipped}, imported=imported)

    if pending:
        from visiofirm.services import runs

        run = runs.create_import_run(repo, pending, model="text_region", source=source.name)
        for image_id, items in pending.items():
            repo.replace_annotations(image_id, items, user_id=None, mark_reviewed=False, run_id=run.id)
    workflow.imported(repo, list(pending))
    logger.info("Imported OCR annotations for %d images", len(pending))
    return len(pending)
