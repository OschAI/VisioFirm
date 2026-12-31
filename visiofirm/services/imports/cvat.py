"""Reading CVAT XML 1.1, images and video tracks.

Attributes are reconciled against the class schema, track-scoped values go to ``video_track`` and
frame-scoped ones to the frame's annotation. CVAT's own files without our metadata import too,
matching the project's classes by name as the other importers do.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path

from pydantic import JsonValue

from visiofirm.annotypes.keypoints import validate_skeleton
from visiofirm.core.fields import ClassSchema, dump_values, reconcile_values
from visiofirm.core.geometry import rotated_corners
from visiofirm.domain import Annotation, AnnotationKind, ImageRecord, VideoRecord
from visiofirm.errors import ValidationFailed
from visiofirm.services.imports import attributes, shapes
from visiofirm.services.imports.names import NameMatcher
from visiofirm.services.imports.reading import Reading, Target, each, refusing, unsaid
from visiofirm.services.imports.report import NO_GEOMETRY, PAST_THE_END, TURNED
from visiofirm.services.imports.values import Pair, Unreadable, xml_of
from visiofirm.services.media.frames_in_file import FramesInFile

# By CVAT's name of a shape, the annotation type that holds it.
_HOLDERS = {
    "box": "box",
    "polygon": "polygon",
    "polyline": "polyline",
    "points": "point",
    "skeleton": "keypoints",
}


def _opened(path: Path) -> ET.Element:
    root = xml_of(path, "CVAT XML")
    if root.tag != "annotations":
        raise Unreadable("not CVAT XML: no <annotations> root")
    return root


def read_images(files: list[Path], target: Target) -> Iterator[Reading]:
    return each(files, target.among({name} for name in _image_names(files)), _read_images)


def _image_names(files: list[Path]) -> set[str]:
    names: set[str] = set()
    for path in files:
        with refusing(unsaid):
            names.update(image.get("name") or "" for image in _opened(path).iterfind("image"))
    return names


def _read_images(path: Path, reading: Reading) -> None:
    root = _opened(path)
    reading.labels = reading.labels.among(shape.get("label") for shape in root.iterfind("image/*"))
    pictures, kind = reading.target.pictures, reading.target.kind.key
    for image in root.iterfind("image"):
        drawn = [element for element in image if element.tag in _HOLDERS]
        size = image.get("width"), image.get("height")
        picture = reading.picture(image.get("name") or "", pictures.find, times=len(drawn), size=size)
        if picture is None:
            continue
        for element in drawn:
            schema = reading.target.schemas.get(reading.labels.match(element.get("label")) or "")
            shape = partial(_of_image, kind=kind, element=element, schema=schema)
            if reading.put(element.get("label"), picture, shape, attributes.of_element(element, schema)):
                reading.leave_out(TURNED, times=kind == "box" and _is_turned(element))


def _of_image(
    label: str, _picture: ImageRecord, *, kind: str, element: ET.Element, schema: ClassSchema | None
) -> Annotation | None:
    return _shape(label, kind, element, schema)


def _shape(label: str, kind: str, element: ET.Element, schema: ClassSchema | None) -> Annotation | None:
    """One CVAT shape as the task's annotation; None when the type cannot hold it."""
    if not shapes.holds(kind, _HOLDERS.get(element.tag, "")):
        return None
    if element.tag == "box":
        try:
            left, top, right, bottom = (float(element.get(key, "")) for key in ("xtl", "ytl", "xbr", "ybr"))
        except ValueError:
            return None
        return _turned(label, kind, element, shapes.box_around(label, [(left, top), (right, bottom)]))
    if kind == "keypoints":
        try:
            return shapes.pose(label, _joints(element, schema))
        except ValueError:
            return None
    points = _points(element)
    if kind == "polyline":
        return shapes.line(label, points)
    if kind == "point":
        return shapes.point(label, points)
    try:
        return shapes.polygon(label, points)
    except ValidationFailed:
        return None


def _rotation(element: ET.Element) -> float:
    """In degrees; none where the file has no number."""
    try:
        found = float(element.get("rotation") or 0)
    except ValueError:
        return 0.0
    return found if math.isfinite(found) else 0.0


def _is_turned(element: ET.Element) -> bool:
    """Whether it is not the upright box; half a turn gives the same one."""
    return _rotation(element) % 180 != 0


def _turned(label: str, kind: str, element: ET.Element, upright: Annotation | None) -> Annotation | None:
    """A box turned about its centre: as such where the task has them, else its outline, or the box around that."""
    if upright is None or upright.box is None or (kind != "obb" and not _is_turned(element)):
        return upright
    turned = shapes.turned_box(label, upright.box, _rotation(element))
    if kind == "obb":
        return turned
    corners = rotated_corners(turned)
    make = shapes.polygon if kind == "polygon" else shapes.box_around
    return make(label, list(zip(corners[0::2], corners[1::2])))


def _points(element: ET.Element) -> list[Pair]:
    found: list[Pair] = []
    for text in (element.get("points") or "").replace("\n", ";").split(";"):
        if not text.strip():
            continue
        cells = text.strip().replace(" ", ",").split(",")
        if len(cells) < 2:
            raise ValueError(f"bad point {text!r}")
        found.append((float(cells[0]), float(cells[1])))
    return found


def _joints(element: ET.Element, schema: ClassSchema | None) -> list[tuple[float, float, int]]:
    """In the order of the class's skeleton, those that are missing as not labelled; without one, as they come."""
    found: list[tuple[str | None, tuple[float, float, int]]] = []
    for child in element.iterfind("points"):
        if points := _points(child):
            seen = 0 if child.get("outside") == "1" else 1 if child.get("occluded") == "1" else 2
            found.append((child.get("label"), (*points[0], seen)))
    if schema is None or schema.skeleton is None:
        return [joint for _name, joint in found]
    by_name = dict(found)
    return [by_name.get(joint.name, (0.0, 0.0, 0)) for joint in schema.skeleton.points]


@dataclass(slots=True)
class FoundTrack:
    """An object of a video through its frames."""

    label: str
    attributes: str | None
    shapes: list[tuple[int, Annotation]]
    """Each with the number of its frame, in their order."""


@dataclass(slots=True)
class VideoReading(Reading):
    video: VideoRecord | None = None
    tracks: list[FoundTrack] = field(default_factory=list)


def read_videos(
    files: list[Path],
    target: Target,
    videos: Sequence[VideoRecord],
    frames_of: Callable[[VideoRecord], FramesInFile],
) -> Iterator[VideoReading]:
    for path in files:
        reading = VideoReading(path.relative_to(target.folder).as_posix(), target, target.names)
        with refusing(reading.refuse):
            _read_tracks(path, reading, videos, frames_of)
        if reading.refused:
            reading.video = None
        yield reading


def _read_tracks(
    path: Path,
    reading: VideoReading,
    videos: Sequence[VideoRecord],
    frames_of: Callable[[VideoRecord], FramesInFile],
) -> None:
    root = _opened(path)
    name = root.findtext("meta/task/name") or path.stem
    video = _named((name, path.stem), videos)
    frames = frames_of(video)
    reading.entries = "tracks"
    reading.video, reading.labels = video, _labels(root, reading.labels)
    for element in root.iterfind("track"):
        label = reading.labels.match(element.get("label"))
        if not label:
            reading.skip_unlisted(element.get("label"))
            continue
        track = _track(element, label, reading)
        if reading.target.kind.key == "box":
            drawn = (box for box in element.iterfind("box") if box.get("outside") != "1")
            reading.leave_out(TURNED, times=sum(map(_is_turned, drawn)))
        if not track.shapes:
            reading.skip(NO_GEOMETRY)
            continue
        placed = [(frames.frame_at(place), annotation) for place, annotation in track.shapes]
        track.shapes = [
            (number, annotation)
            for number, annotation in placed
            if not video.frame_count or 0 <= number < video.frame_count
        ]
        reading.leave_out(PAST_THE_END, times=len(placed) - len(track.shapes))
        reading.tracks.append(track)
        reading.kept += 1


def _labels(root: ET.Element, names: NameMatcher) -> NameMatcher:
    return names.among(track.get("label") for track in root.iterfind("track"))


def _named(names: Sequence[str], videos: Sequence[VideoRecord]) -> VideoRecord:
    """The video of one of these names, or else the only one of such a name but for its ending."""
    for told in (str, str.lower, _stem):
        for name in names:
            same = [video for video in videos if told(video.name) == told(name)]
            if len(same) == 1:
                return same[0]
            if same:
                alike = ", ".join(sorted(video.name for video in same))
                raise Unreadable(f"more than one video of the project fits {name}: {alike}")
    raise Unreadable("no matching video in the project")


def _stem(name: str) -> str:
    return Path(name).stem.lower()


def _track(element: ET.Element, label: str, reading: Reading) -> FoundTrack:
    """The shapes of a track by their places in the file; a value holds until a later shape gives another."""
    schema, kind = reading.target.schemas.get(label), reading.target.kind.key
    drawn = [child for child in element if child.tag in ("box", "polygon", "skeleton")]
    values: dict[str, JsonValue] = {}
    found: list[tuple[int, Annotation]] = []
    for child in sorted(drawn, key=_place):
        if _is_outside(child):
            continue
        given = attributes.of_element(child, schema)
        attributes.tell_unfit(given, schema.attributes if schema else (), reading.leave_out)
        values = {key: value for key, value in (values | given).items() if value is not None}
        try:
            annotation = _shape(label, kind, child, schema)
        except (ValueError, ValidationFailed):
            continue
        if annotation is None:
            continue
        if annotation.kind is AnnotationKind.KEYPOINTS and schema is not None:
            validate_skeleton(annotation, schema.skeleton)
        found.append((_place(child), replace(annotation, attributes=_kept(schema, values, of_track=False))))
    return FoundTrack(label, _kept(schema, values, of_track=True), found)


def _is_outside(element: ET.Element) -> bool:
    """Whether the track is not there from here on; CVAT says it of each joint of a skeleton."""
    joints = element.findall("points") if element.tag == "skeleton" else []
    return element.get("outside") == "1" or (
        bool(joints) and all(joint.get("outside") == "1" for joint in joints)
    )


def _place(element: ET.Element) -> int:
    try:
        return int(float(element.get("frame") or 0))
    except (ValueError, OverflowError):
        return 0


def _kept(schema: ClassSchema | None, values: Mapping[str, JsonValue], *, of_track: bool) -> str | None:
    """The values that belong to the whole track, or to one frame of it."""
    defs = [d for d in (schema.attributes if schema else ()) if (d.scope == "track") is of_track]
    return dump_values(reconcile_values(defs, {d.key: values[d.key] for d in defs if d.key in values}))
