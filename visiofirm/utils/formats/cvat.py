"""CVAT XML 1.1: images and video tracks, with attributes, skeletons and mutable attributes.

Images export one ``annotations/annotations.xml`` carrying every image, its
boxes, polygons, polylines, points and skeleton poses, each with its class
attributes as ``<attribute>`` children. Video projects export one XML per
video: every persistent track (``annotation.track_id``) becomes a ``<track>``
holding one shape per annotated frame, skeleton tracks carry their joints and
mutable attributes (W5v's per-track and per-frame scopes) travel on the
shapes where they change.

The importers read the same shapes back: attributes are reconciled against the
class schema, track-scoped values go to ``video_track`` and frame-scoped ones
to the frame's annotation. CVAT's own files without our metadata import too,
matching the project's classes by name as the other importers do.
"""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any

from visiofirm.domain import (
    Annotation,
    AnnotationKind,
    BBox,
    ImageRecord,
    Polygon,
    VideoRecord,
)
from visiofirm.errors import ValidationFailed
from visiofirm.fields import ClassSchema, dump_values, load_values
from visiofirm.utils.export_text import xml_text
from visiofirm.utils.export_utils import _add_image, _context
from visiofirm.utils.formats import apply_attributes, attr_text, parse_attributes

if TYPE_CHECKING:  # pragma: no cover - typing only
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.utils.video_export_utils import ExportOptions, VideoExport

logger = logging.getLogger(__name__)

CVAT_VERSION = "1.1"
XML_DECLARATION = '<?xml version="1.0" encoding="utf-8"?>\n'


# ------------------------------------------------------------------ writing
def _point_text(x: float, y: float) -> str:
    return f"{x!r},{y!r}"


def _points_text(pairs: Sequence[tuple[float, float]]) -> str:
    return ";".join(_point_text(x, y) for x, y in pairs)


def _attribute_values(annotation: Annotation) -> dict[str, Any]:
    return load_values(annotation.attributes) if annotation.attributes else {}


def _write_attributes(parent: ET.Element, values: Mapping[str, Any], schema: ClassSchema | None) -> None:
    if schema is None:
        return
    by_key = {defn.key: defn for defn in schema.attributes}
    for key in sorted(values):
        if key not in by_key:
            continue
        child = ET.SubElement(parent, "attribute", {"name": key})
        child.text = attr_text(values[key])


def _skeleton_names(schema: ClassSchema | None) -> list[str]:
    if schema is not None and schema.skeleton is not None:
        return [point.name for point in schema.skeleton.points]
    return []


def _meta_element(repo: ProjectRepository, *, video: bool) -> ET.Element:
    schemas = repo.class_schemas()
    meta = ET.Element("meta")
    task = ET.SubElement(meta, "task")
    info = repo.info()
    ET.SubElement(task, "id").text = "0"
    ET.SubElement(task, "name").text = info.name
    ET.SubElement(task, "size").text = "0"
    ET.SubElement(task, "mode").text = "annotation"
    ET.SubElement(task, "overlap").text = "0"
    ET.SubElement(task, "bugtracker").text = ""
    ET.SubElement(task, "created").text = ""
    ET.SubElement(task, "updated").text = ""
    ET.SubElement(task, "start_frame").text = "0"
    ET.SubElement(task, "stop_frame").text = "0"
    ET.SubElement(task, "frame_filter").text = ""
    ET.SubElement(task, "z_order").text = "False"
    labels = ET.SubElement(task, "labels")
    kind_key = repo.task.type_key
    for name in repo.classes():
        label = ET.SubElement(labels, "label")
        ET.SubElement(label, "name").text = name
        ET.SubElement(label, "color").text = "#c06060"
        if kind_key == "keypoints":
            ET.SubElement(label, "type").text = "skeleton"
        schema = schemas.get(name)
        if kind_key == "keypoints" and schema is not None and schema.skeleton is not None:
            sublabels = ET.SubElement(label, "sublabels")
            for point in schema.skeleton.points:
                sublabel = ET.SubElement(sublabels, "label")
                ET.SubElement(sublabel, "name").text = point.name
                ET.SubElement(sublabel, "color").text = point.color or "#c06060"
        if schema is not None and schema.attributes:
            attrs = ET.SubElement(label, "attributes")
            for defn in schema.attributes:
                entry = ET.SubElement(attrs, "attribute")
                ET.SubElement(entry, "name").text = defn.key
                mutable = "True" if video and defn.scope in ("track", "frame") else "False"
                ET.SubElement(entry, "mutable").text = mutable
                input_type = {
                    "bool": "checkbox",
                    "boolean": "checkbox",
                    "select": "select",
                    "choice": "select",
                    "multi": "select",
                    "number": "number",
                    "count": "number",
                    "rating": "number",
                }.get(defn.type, "text")
                ET.SubElement(entry, "input_type").text = input_type
                default = "" if defn.default is None else attr_text(defn.default)
                if defn.type in ("bool", "boolean") and not default:
                    default = "False"
                ET.SubElement(entry, "default_value").text = default
                ET.SubElement(entry, "values").text = "\n".join(defn.options)
    return meta


def _box_element(
    tag: str,
    annotation: Annotation,
    schema: ClassSchema | None,
    values: Mapping[str, Any],
    *,
    extra: Mapping[str, str] | None = None,
) -> ET.Element:
    box = annotation.box
    if box is None:
        raise ValidationFailed("A CVAT box needs a box", label=annotation.label)
    attrs: dict[str, str] = {
        "label": annotation.label,
        "source": "manual",
        "occluded": "0",
    }
    if extra:
        attrs.update(extra)
    attrs.update(
        {
            "xtl": repr(box.x),
            "ytl": repr(box.y),
            "xbr": repr(box.x + box.width),
            "ybr": repr(box.y + box.height),
            "z_order": "0",
        }
    )
    element = ET.Element(tag, attrs)
    _write_attributes(element, values, schema)
    return element


def _shape_element(
    annotation: Annotation,
    schema: ClassSchema | None,
    values: Mapping[str, Any],
    *,
    frame: int | None = None,
) -> ET.Element | None:
    extra: dict[str, str] = {}
    if frame is not None:
        extra = {"frame": str(frame), "keyframe": "1"}
    kind = annotation.kind
    base = {"label": annotation.label, "source": "manual", "occluded": "0", **extra}
    if kind in (AnnotationKind.RECT, AnnotationKind.OBBOX):
        return _box_element("box", annotation, schema, values, extra=extra or None)
    attrs = {**base, "z_order": "0"}
    if kind is AnnotationKind.POLYGON and annotation.polygon is not None:
        pts = list(annotation.polygon.points)
        pairs = [(pts[i], pts[i + 1]) for i in range(0, len(pts), 2)]
        element = ET.Element("polygon", {**attrs, "points": _points_text(pairs)})
        _write_attributes(element, values, schema)
        return element
    if kind is AnnotationKind.POLYLINE:
        from visiofirm.annotypes.polyline import points_of

        element = ET.Element(
            "polyline",
            {**attrs, "points": _points_text([(float(x), float(y)) for x, y in points_of(annotation)])},
        )
        _write_attributes(element, values, schema)
        return element
    if kind is AnnotationKind.POINT:
        from visiofirm.annotypes.point import point_of

        x, y = point_of(annotation)
        element = ET.Element("points", {**attrs, "points": _point_text(x, y)})
        _write_attributes(element, values, schema)
        return element
    if kind is AnnotationKind.KEYPOINTS:
        from visiofirm.annotypes.keypoints import points_of

        element = ET.Element("skeleton", attrs)
        names = _skeleton_names(schema)
        for index, (x, y, v) in enumerate(points_of(annotation)):
            joint = names[index] if index < len(names) else f"p{index}"
            child_attrs = {
                "label": joint,
                "occluded": "1" if v == 1 else "0",
                "outside": "1" if v == 0 else "0",
                "points": _point_text(x, y),
                "z_order": "0",
            }
            if frame is not None:
                child_attrs["frame"] = str(frame)
            ET.SubElement(element, "points", child_attrs)
        _write_attributes(element, values, schema)
        return element
    return None


def _xml_bytes(root: ET.Element) -> bytes:
    ET.indent(root, space="  ")
    return (XML_DECLARATION + xml_text(ET.tostring(root, encoding="unicode")) + "\n").encode("utf-8")


def generate_cvat_xml_export(repo: ProjectRepository, splits: dict[str, list[ImageRecord]]) -> BytesIO:
    """CVAT XML 1.1 for image projects: one ``annotations/annotations.xml`` plus images."""
    context = _context(repo, splits)
    root = ET.Element("annotations")
    ET.SubElement(root, "version").text = CVAT_VERSION
    root.append(_meta_element(repo, video=False))

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        image_id = 0
        for split_name, records in context.splits.items():
            for record in records:
                _add_image(archive, f"images/{split_name}/{Path(record.path).name}", record.path)
                image_el = ET.SubElement(
                    root,
                    "image",
                    {
                        "id": str(image_id),
                        "name": Path(record.path).name,
                        "width": str(record.width),
                        "height": str(record.height),
                    },
                )
                for annotation in context.of(record):
                    schema = context.schema(annotation.label)
                    values = _attribute_values(annotation)
                    element = _shape_element(annotation, schema, values)
                    if element is not None:
                        image_el.append(element)
                image_id += 1
        archive.writestr("annotations/annotations.xml", _xml_bytes(root))
    buffer.seek(0)
    return buffer


def generate_cvat_video_export(
    repo: ProjectRepository, exports: Sequence[VideoExport], options: ExportOptions
) -> BytesIO:
    """CVAT XML 1.1 per video: persistent tracks, skeleton tracks and mutable attributes."""
    from visiofirm.utils.video_export_utils import _add_videos_to_zip

    schemas = repo.class_schemas()
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for export in exports:
            frames = list(export.frames)
            annotations = repo.annotations_by_image([frame.image_id for frame in frames])
            track_rows = {track.track_id: track for track in repo.tracks(export.video.video_id)}
            track_values = {
                tid: load_values(track.attributes) if track.attributes else {}
                for tid, track in track_rows.items()
            }
            max_track = max(track_rows) if track_rows else 0
            synthetic = max_track

            # Group each object's frames by persistent track, or alone when untracked.
            grouped: dict[object, dict[str, Any]] = {}
            for frame in frames:
                for annotation in annotations.get(frame.image_id, []):
                    if annotation.track_id is not None and annotation.track_id in track_rows:
                        key: object = ("track", annotation.track_id)
                        track_id = annotation.track_id
                        label = annotation.label or track_rows[track_id].label
                        base_attrs = dict(track_values.get(track_id, {}))
                    else:
                        key = ("annotation", annotation.annotation_id, frame.frame_number)
                        synthetic += 1
                        track_id = synthetic
                        label = annotation.label
                        base_attrs = {}
                    entry = grouped.setdefault(
                        key,
                        {"id": track_id, "label": label, "base": base_attrs, "items": []},
                    )
                    entry["items"].append((frame.frame_number, annotation))

            root = ET.Element("annotations")
            ET.SubElement(root, "version").text = CVAT_VERSION
            meta = _meta_element(repo, video=True)
            task_meta = meta.find("task")
            if task_meta is not None:
                name_el = task_meta.find("name")
                if name_el is not None:
                    name_el.text = export.name
                stop = task_meta.find("stop_frame")
                if stop is not None:
                    stop.text = str(max(0, export.video.frame_count - 1))
            root.append(meta)

            for entry in sorted(grouped.values(), key=lambda item: item["id"]):
                track_el = ET.SubElement(
                    root,
                    "track",
                    {"id": str(entry["id"]), "label": entry["label"], "source": "manual"},
                )
                effective: dict[str, Any] = dict(entry["base"])
                for number, annotation in sorted(entry["items"], key=lambda pair: pair[0]):
                    frame_attrs = _attribute_values(annotation)
                    effective.update(frame_attrs)
                    schema = schemas.get(annotation.label)
                    element = _shape_element(annotation, schema, effective, frame=number)
                    if element is not None:
                        track_el.append(element)
            archive.writestr(f"annotations/{Path(export.name).stem}.xml", _xml_bytes(root))
        _add_videos_to_zip(archive, list(exports))
    buffer.seek(0)
    return buffer


# ------------------------------------------------------------------ reading
def _parse_points(text: str | None) -> list[tuple[float, float]]:
    if not text:
        return []
    pairs: list[tuple[float, float]] = []
    for pair in text.replace("\n", ";").split(";"):
        pair = pair.strip()
        if not pair:
            continue
        parts = pair.replace(" ", ",").split(",")
        if len(parts) < 2:
            raise ValueError(f"bad point {pair!r}")
        pairs.append((float(parts[0]), float(parts[1])))
    return pairs


def _skeleton_points(element: ET.Element, schema: ClassSchema | None) -> list[tuple[float, float, int]]:
    children = [child for child in element if child.tag == "points"]
    names = _skeleton_names(schema)
    if names:
        by_name = {name: index for index, name in enumerate(names)}
        placed: list[tuple[float, float, int] | None] = [None] * len(names)
        for child in children:
            name = child.get("label")
            if name not in by_name:
                continue
            pairs = _parse_points(child.get("points"))
            if not pairs:
                continue
            x, y = pairs[0]
            v = 0 if child.get("outside") == "1" else (1 if child.get("occluded") == "1" else 2)
            placed[by_name[name]] = (x, y, v)
        return [point if point is not None else (0.0, 0.0, 0) for point in placed]
    points: list[tuple[float, float, int]] = []
    for child in children:
        pairs = _parse_points(child.get("points"))
        if not pairs:
            continue
        x, y = pairs[0]
        v = 0 if child.get("outside") == "1" else (1 if child.get("occluded") == "1" else 2)
        points.append((x, y, v))
    return points


def _annotation_from_shape(
    type_key: str, label: str, element: ET.Element, schema: ClassSchema | None
) -> Annotation | None:
    """One CVAT image shape as the task's annotation; ``None`` when the type cannot hold it."""
    tag = element.tag
    if tag == "box":
        if type_key != "box":
            return None
        try:
            xtl, ytl = float(element.get("xtl", "")), float(element.get("ytl", ""))
            xbr, ybr = float(element.get("xbr", "")), float(element.get("ybr", ""))
        except ValueError:
            return None
        box = BBox(min(xtl, xbr), min(ytl, ybr), max(abs(xbr - xtl), 1e-3), max(abs(ybr - ytl), 1e-3))
        return Annotation(label=label, kind=AnnotationKind.RECT, box=box)
    if tag == "polygon":
        if type_key != "polygon":
            return None
        pairs = _parse_points(element.get("points"))
        if len(pairs) < 3:
            return None
        flat = [value for pair in pairs for value in pair]
        try:
            return Annotation(label=label, kind=AnnotationKind.POLYGON, polygon=Polygon.from_flat(flat))
        except ValidationFailed:
            return None
    if tag == "polyline":
        if type_key != "polyline":
            return None
        from visiofirm.annotypes.polyline import PolylineGeometry

        pairs = _parse_points(element.get("points"))
        if len(pairs) < 2:
            return None
        geometry = PolylineGeometry.model_validate({"points": pairs})
        from visiofirm.annotypes.extended import derived_bbox

        return Annotation(
            label=label,
            kind=AnnotationKind.POLYLINE,
            box=derived_bbox([tuple(p) for p in geometry.points]),
            geometry=geometry.model_dump_json(),
        )
    if tag == "points":
        if type_key != "point":
            return None
        from visiofirm.annotypes.point import PointGeometry

        pairs = _parse_points(element.get("points"))
        if not pairs:
            return None
        geometry = PointGeometry.model_validate({"x": pairs[0][0], "y": pairs[0][1]})
        return Annotation(label=label, kind=AnnotationKind.POINT, geometry=geometry.model_dump_json())
    if tag == "skeleton":
        if type_key != "keypoints":
            return None
        from visiofirm.annotypes.extended import derived_bbox
        from visiofirm.annotypes.keypoints import KeypointsGeometry

        points = _skeleton_points(element, schema)
        if not points:
            return None
        try:
            geometry = KeypointsGeometry.model_validate({"points": points})
        except ValueError:
            return None
        placed = [p for p in geometry.points if p[2] > 0] or list(geometry.points)
        box = derived_bbox([tuple(p) for p in placed])
        return Annotation(
            label=label,
            kind=AnnotationKind.KEYPOINTS,
            box=box,
            geometry=geometry.model_dump_json(exclude_none=True),
        )
    return None


def _image_shapes(
    image_el: ET.Element,
    type_key: str,
    matcher: Any,
    schemas: Mapping[str, ClassSchema],
    counts: dict[str, int],
) -> list[Annotation]:
    from visiofirm.services.importing import _bump
    from visiofirm.utils.file_utils import BAD_GEOMETRY, NO_CLASS, NO_GEOMETRY

    found: list[Annotation] = []
    for child in image_el:
        if child.tag not in ("box", "polygon", "polyline", "points", "skeleton"):
            continue
        raw_label = child.get("label") or ""
        label = matcher.match(raw_label)
        if not label:
            _bump(counts, NO_CLASS)
            continue
        schema = schemas.get(label)
        try:
            annotation = _annotation_from_shape(type_key, label, child, schema)
        except (ValueError, ValidationFailed):
            _bump(counts, BAD_GEOMETRY)
            continue
        if annotation is None:
            _bump(counts, NO_GEOMETRY)
            continue
        raw_attrs = parse_attributes(child, schema)
        found.append(apply_attributes(annotation, raw_attrs, schema))
    return found


def import_cvat_images(
    repo: ProjectRepository,
    files: Sequence[Path],
    by_name: Mapping[str, ImageRecord],
    matcher: Any,
    schemas: Mapping[str, ClassSchema],
    rejected: list[Any] | None = None,
) -> dict[int, list[Annotation]]:
    """Read CVAT XML image files into pending annotations keyed by image id."""
    from visiofirm.services.importing import _bump, _ignore_file, _report_skips
    from visiofirm.utils.file_utils import NO_MATCHING_IMAGE

    type_key = repo.task.type_key
    pending: dict[int, list[Annotation]] = {}
    by_stem = {Path(record.path).stem.lower(): record for record in by_name.values()}
    source_root = _common_root(files)
    for path in files:
        filename = _relative(path, source_root)
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            root = ET.fromstring(text)
        except (OSError, ET.ParseError) as exc:
            _ignore_file(rejected, filename, f"not CVAT XML: {exc}")
            continue
        if root.tag != "annotations":
            _ignore_file(rejected, filename, "not CVAT XML: no <annotations> root")
            continue
        counts: dict[str, int] = {}
        imported = 0
        labels = matcher.among(shape.get("label") for shape in root.iterfind("image/*"))
        for image_el in root.findall("image"):
            name = image_el.get("name") or ""
            record = by_name.get(Path(name).name.lower()) or by_stem.get(Path(name).stem.lower())
            if record is None:
                for child in image_el:
                    if child.tag in ("box", "polygon", "polyline", "points", "skeleton"):
                        _bump(counts, NO_MATCHING_IMAGE)
                continue
            found = _image_shapes(image_el, type_key, labels, schemas, counts)
            if found:
                pending.setdefault(record.image_id, []).extend(found)
                imported += len(found)
        total = imported + sum(counts.values())
        _report_skips(rejected, filename, total, counts, imported=imported)
    return pending


def _common_root(files: Sequence[Path]) -> Path:
    """The folder the file names are reported relative to: their shared parent."""
    if not files:
        return Path(".")
    return Path(files[0]).parent


def _relative(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return path.name


def _match_video(name: str, videos: Sequence[VideoRecord]) -> VideoRecord | None:
    lowered = name.lower()
    stem = Path(name).stem.lower()
    for video in videos:
        if video.name.lower() == lowered or Path(video.name).stem.lower() == stem:
            return video
    return None


def _shape_frame(element: ET.Element, fallback: int) -> int:
    raw = element.get("frame")
    if raw is None:
        return fallback
    try:
        return int(float(raw))
    except ValueError:
        return fallback


def import_cvat_videos(
    repo: ProjectRepository,
    files: Sequence[Path],
    matcher: Any,
    schemas: Mapping[str, ClassSchema],
    rejected: list[Any] | None = None,
) -> int:
    """Read CVAT XML video tracks into a video project; returns the frames annotated."""
    from visiofirm.services.importing import _ignore_file
    from visiofirm.utils.file_utils import NO_CLASS

    type_key = repo.task.type_key
    videos = repo.videos()
    touched: set[int] = set()
    source_root = _common_root(files)
    for path in files:
        filename = _relative(path, source_root)
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            root = ET.fromstring(text)
        except (OSError, ET.ParseError) as exc:
            _ignore_file(rejected, filename, f"not CVAT XML: {exc}")
            continue
        if root.tag != "annotations":
            _ignore_file(rejected, filename, "not CVAT XML: no <annotations> root")
            continue
        meta_name = root.findtext("meta/task/name") or path.stem
        video = _match_video(meta_name, videos) or _match_video(path.stem, videos)
        if video is None:
            _ignore_file(rejected, filename, "no matching video in the project")
            continue

        pending: dict[int, list[Annotation]] = {}
        labels = matcher.among(track.get("label") for track in root.iterfind("track"))
        for track_el in root.findall("track"):
            label = labels.match(track_el.get("label") or "")
            if not label:
                logger.debug("%s: skipped a track: %s", filename, NO_CLASS)
                continue
            schema = schemas.get(label)
            defs = {defn.key: defn for defn in (schema.attributes if schema is not None else ())}
            shapes = [child for child in track_el if child.tag in ("box", "polygon", "skeleton")]
            if not shapes:
                continue
            shapes.sort(key=lambda el: _shape_frame(el, 0))
            effective: dict[str, Any] = {}
            frame_items: list[tuple[int, Annotation]] = []
            for shape in shapes:
                frame_number = _shape_frame(shape, 0)
                if shape.get("outside") == "1":
                    continue
                parsed = parse_attributes(shape, schema)
                effective.update(parsed)
                try:
                    annotation = _annotation_from_shape(type_key, label, shape, schema)
                except (ValueError, ValidationFailed):
                    continue
                if annotation is None:
                    continue
                frame_values = {
                    key: value
                    for key, value in effective.items()
                    if not defs.get(key) or defs[key].scope != "track"
                }
                from visiofirm.fields import reconcile_values

                annotation = replace(
                    annotation,
                    attributes=dump_values(
                        reconcile_values(
                            [defn for defn in (schema.attributes if schema else ()) if defn.scope != "track"],
                            frame_values,
                        )
                    ),
                )
                if annotation.kind is AnnotationKind.KEYPOINTS and schema is not None:
                    from visiofirm.annotypes.keypoints import validate_skeleton

                    validate_skeleton(annotation, schema.skeleton)
                frame_items.append((frame_number, annotation))

            if not frame_items:
                continue
            track_attrs = dump_values(
                reconcile_values(
                    [defn for defn in (schema.attributes if schema else ()) if defn.scope == "track"],
                    {
                        key: value
                        for key, value in effective.items()
                        if defs.get(key) and defs[key].scope == "track"
                    },
                )
            )
            track = repo.create_track(video.video_id, label, attributes=track_attrs, created_by=None)
            for frame_number, annotation in frame_items:
                if video.frame_count and not 0 <= frame_number < video.frame_count:
                    continue
                image_id = repo.frame_image_id(video.video_id, frame_number)
                pending.setdefault(image_id, []).append(replace(annotation, track_id=track.track_id))

        for image_id, items in pending.items():
            repo.replace_annotations(image_id, items, user_id=None, mark_reviewed=False)
            touched.add(image_id)

    logger.info("Imported CVAT video annotations for %d frames", len(touched))
    return len(touched)


__all__ = [
    "generate_cvat_video_export",
    "generate_cvat_xml_export",
    "import_cvat_images",
    "import_cvat_videos",
]
