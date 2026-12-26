"""CVAT XML 1.1: images and video tracks, with attributes, skeletons and mutable attributes.

Images export one ``annotations/annotations.xml`` carrying every image, its
boxes, polygons, polylines, points and skeleton poses, each with its class
attributes as ``<attribute>`` children. Video projects export one XML per
video: every persistent track (``annotation.track_id``) becomes a ``<track>``
holding one shape per annotated frame, skeleton tracks carry their joints and
mutable attributes (W5v's per-track and per-frame scopes) travel on the
shapes where they change. CVAT holds a shape until the next one, so where an
object is gone its last shape is written again with ``outside="1"``.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import zip_longest
from pathlib import Path
from zipfile import ZipFile

from pydantic import JsonValue

from visiofirm.annotypes import polyline
from visiofirm.annotypes.coordinates import point_of, points_of
from visiofirm.core.fields import AttributeDef, ClassSchema, load_values
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.services.exports.contents import Contents
from visiofirm.services.exports.pictures import with_pictures
from visiofirm.services.exports.text import xml_text
from visiofirm.services.exports.video_frames import VideoContents, VideoExport, add_videos
from visiofirm.services.versions.tasks import with_labels

Values = Mapping[str, JsonValue]

_COLOUR = "#c06060"
_INPUTS = {
    "bool": "checkbox",
    "boolean": "checkbox",
    "select": "select",
    "choice": "select",
    "multi": "select",
    "number": "number",
    "count": "number",
    "rating": "number",
}


def write_images(contents: Contents, archive: ZipFile) -> None:
    """One ``annotations/annotations.xml`` plus the images."""
    name = contents.repo.project.info().name
    root = _document(_meta(name, contents.shape, contents.schemas))
    place = 0
    for split, records in contents.splits.items():
        for record in with_pictures(archive, f"images/{split}", records):
            size = {"width": str(record.width), "height": str(record.height)}
            image = ET.SubElement(root, "image", {"id": str(place), "name": Path(record.path).name, **size})
            for annotation in contents.of(record):
                values = load_values(annotation.attributes)
                _add_shape(image, annotation, contents.schemas.get(annotation.label), values)
            place += 1
    archive.writestr("annotations/annotations.xml", _written(root))


def write_videos(contents: VideoContents, archive: ZipFile) -> None:
    """One document per video: persistent tracks, skeleton tracks and mutable attributes."""
    classes = contents.repo.classes.schemas()
    for export in contents.videos:
        tracks = _tracks(contents, export)
        labels = with_labels(classes, (track.label for track in tracks))
        root = _document(_meta(export.name, contents.shape, labels, frames=export.video.frame_count))
        for track in sorted(tracks, key=lambda track: track.number):
            names = {"id": str(track.number), "label": track.label, "source": "manual"}
            element = ET.SubElement(root, "track", names)
            given: set[str] = set()
            shapes = sorted(track.shapes, key=lambda placed: placed[0])
            for (frame, annotation), following in zip_longest(shapes, (frame for frame, _ in shapes[1:])):
                values = {**track.values, **load_values(annotation.attributes)}
                # A value holds in CVAT until another is given: one that is gone is written as empty.
                gone = dict.fromkeys(given - values.keys(), "")
                given |= values.keys()
                schema = classes.get(annotation.label)
                _add_shape(element, annotation, schema, values | gone, frame=frame)
                left = _left_at(export, frame, following)
                if left is not None:
                    _add_shape(element, annotation, schema, values | gone, frame=left, outside=True)
        archive.writestr(f"annotations/{Path(export.name).stem}.xml", _written(root))
    add_videos(archive, contents.videos)


def _left_at(export: VideoExport, frame: int, following: int | None) -> int | None:
    """The first frame after ``frame`` where a track is not, up to its ``following`` shape; None if there is none.

    Only the frames that the project asks for count: CVAT fills in those between them.
    """
    after = bisect_right(export.places, frame)
    left = export.places[after] if after < len(export.places) else frame + 1
    return left if left < (export.video.frame_count if following is None else following) else None


@dataclass(slots=True)
class _Track:
    number: int
    label: str
    values: Values = field(default_factory=dict)
    shapes: list[tuple[int, Annotation]] = field(default_factory=list)  # each with its frame


def _tracks(contents: VideoContents, export: VideoExport) -> list[_Track]:
    """Each object's frames by its persistent track; an object without one is a track of its own."""
    known = contents.track_values(export)
    unused = max(known, default=0)
    tracks: dict[int, _Track] = {}
    for frame in export.frames:
        for annotation in contents.of(frame):
            number = annotation.track_id
            if number is None or number not in known:
                unused += 1
                number = unused
            if number not in tracks:
                tracks[number] = _Track(number, annotation.label, known.get(number, {}))
            tracks[number].shapes.append((frame.frame_number, annotation))
    return list(tracks.values())


def _document(meta: ET.Element) -> ET.Element:
    root = ET.Element("annotations")
    ET.SubElement(root, "version").text = "1.1"
    root.append(meta)
    return root


def _written(root: ET.Element) -> bytes:
    ET.indent(root, space="  ")
    text = xml_text(ET.tostring(root, encoding="unicode"))
    return f'<?xml version="1.0" encoding="utf-8"?>\n{text}\n'.encode()


def _add_texts(parent: ET.Element, texts: Iterable[tuple[str, str]]) -> None:
    for tag, text in texts:
        ET.SubElement(parent, tag).text = text


def _meta(
    name: str, shape: str, schemas: Mapping[str, ClassSchema], *, frames: int | None = None
) -> ET.Element:
    """The task as CVAT describes it, with its labels; ``frames`` of a video."""
    meta = ET.Element("meta")
    task = ET.SubElement(meta, "task")
    _add_texts(
        task,
        [
            ("id", "0"),
            ("name", name),
            ("size", "0"),
            ("mode", "annotation"),
            ("overlap", "0"),
            ("bugtracker", ""),
            ("created", ""),
            ("updated", ""),
            ("start_frame", "0"),
            ("stop_frame", str(max(0, (frames or 0) - 1))),
            ("frame_filter", ""),
            ("z_order", "False"),
        ],
    )
    labels = ET.SubElement(task, "labels")
    for label, schema in schemas.items():
        _add_label(labels, label, schema, skeleton=shape == "keypoints", video=frames is not None)
    return meta


def _add_label(labels: ET.Element, name: str, schema: ClassSchema, *, skeleton: bool, video: bool) -> None:
    label = ET.SubElement(labels, "label")
    _add_texts(label, [("name", name), ("color", _COLOUR)])
    if skeleton:
        ET.SubElement(label, "type").text = "skeleton"
        if schema.skeleton is not None:
            joints = ET.SubElement(label, "sublabels")
            for joint in schema.skeleton.points:
                texts = [("name", joint.name), ("color", joint.color or _COLOUR)]
                _add_texts(ET.SubElement(joints, "label"), texts)
    if schema.attributes:
        attributes = ET.SubElement(label, "attributes")
        for defn in schema.attributes:
            _add_texts(ET.SubElement(attributes, "attribute"), _described(defn, video=video))


def _described(defn: AttributeDef, *, video: bool) -> list[tuple[str, str]]:
    default = "" if defn.default is None else _value_text(defn.default)
    if defn.type in ("bool", "boolean") and not default:
        default = "False"
    return [
        ("name", defn.key),
        ("mutable", str(video and defn.scope in ("track", "frame"))),
        ("input_type", _INPUTS.get(defn.type, "text")),
        ("default_value", default),
        ("values", "\n".join(defn.options)),
    ]


def _value_text(value: object) -> str:
    """An attribute's value as CVAT writes it: ``True`` and ``False``, and a list as JSON."""
    return json.dumps(value) if isinstance(value, list) else str(value)


def _add_shape(
    parent: ET.Element,
    annotation: Annotation,
    schema: ClassSchema | None,
    values: Values,
    *,
    frame: int | None = None,
    outside: bool = False,
) -> None:
    """An object under its image, or under its track with its ``frame``; nothing for a shape CVAT has not.

    ``outside`` says that the track is not there from this frame on.
    """
    drawn = _drawn(annotation)
    if drawn is None:
        return
    tag, placed = drawn
    names = {"label": annotation.label, "source": "manual", "occluded": "0"}
    if frame is not None:
        names |= {"frame": str(frame), "keyframe": "1", "outside": str(int(outside))}
    # CVAT's own order: the place of a box goes before its layer, that of the others after it.
    layer = {"z_order": "0"}
    element = ET.SubElement(parent, tag, names | (placed | layer if tag == "box" else layer | placed))
    if tag == "skeleton":
        _add_joints(element, annotation, schema, frame, outside=outside)
    known = {defn.key for defn in schema.attributes} if schema is not None else set()
    for key in sorted(known & values.keys()):
        ET.SubElement(element, "attribute", {"name": key}).text = _value_text(values[key])


def _drawn(annotation: Annotation) -> tuple[str, dict[str, str]] | None:
    """The tag of the shape and what says where it is."""
    kind = annotation.kind
    if kind in (AnnotationKind.RECT, AnnotationKind.OBBOX) and annotation.box is not None:
        x1, y1, x2, y2 = annotation.box.xyxy
        return "box", {"xtl": repr(x1), "ytl": repr(y1), "xbr": repr(x2), "ybr": repr(y2)}
    if kind is AnnotationKind.POLYGON and annotation.polygon is not None:
        flat = annotation.polygon.points
        return "polygon", {"points": _points_text(list(zip(flat[0::2], flat[1::2])))}
    if kind is AnnotationKind.POLYLINE:
        return "polyline", {"points": _points_text(polyline.points_of(annotation))}
    if kind is AnnotationKind.POINT:
        return "points", {"points": _points_text([point_of(annotation)])}
    return ("skeleton", {}) if kind is AnnotationKind.KEYPOINTS else None


def _points_text(points: Sequence[tuple[float, float]]) -> str:
    return ";".join(f"{x!r},{y!r}" for x, y in points)


def _add_joints(
    element: ET.Element,
    annotation: Annotation,
    schema: ClassSchema | None,
    frame: int | None,
    *,
    outside: bool,
) -> None:
    joints = schema.skeleton.points if schema is not None and schema.skeleton is not None else ()
    for place, (x, y, visible) in enumerate(points_of(annotation)):
        names = {
            "label": joints[place].name if place < len(joints) else f"p{place}",
            "occluded": "1" if visible == 1 else "0",
            "outside": "1" if outside or visible == 0 else "0",
            "points": _points_text([(x, y)]),
            "z_order": "0",
        }
        ET.SubElement(
            element, "points", names if frame is None else names | {"frame": str(frame), "keyframe": "1"}
        )
