"""Reading YOLO: a label file per picture, and a file with the names of the classes.

That is a ``data.yaml``, or a list with a name in each line: Label Studio's ``classes.txt``, CVAT's ``obj.names``.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from functools import partial
from pathlib import Path
from typing import Protocol, runtime_checkable

import yaml

from visiofirm.annotypes import AnnotationType
from visiofirm.core.geometry import obb_from_corners
from visiofirm.domain import Annotation, AnnotationKind, BBox, ImageRecord, Polygon
from visiofirm.services.imports import shapes
from visiofirm.services.imports.reading import Reading, Target, each, refused
from visiofirm.services.imports.report import MALFORMED, NO_MATCHING_IMAGE
from visiofirm.services.imports.values import Unreadable, lines_of, names_in, rows_of, text_of

CONFIGS = {".yaml", ".yml"}


@runtime_checkable
class ReadsYolo(Protocol):
    """An annotation type that has its own way to be written in YOLO."""

    def from_yolo(self, label: str, values: Sequence[float], width: int, height: int) -> Annotation: ...


_WRITTEN_OUT = 1_000_000  # characters, or a few seconds and some hundred megabytes at worst


class _Config(yaml.SafeLoader):
    """With aliases as long as what they stand for stays small: a few lines of them can be gigabytes."""

    def __init__(self, stream: str) -> None:
        super().__init__(stream)
        self._sizes: dict[int, int] = {}
        self._written_out = 0

    def compose_node(self, parent: yaml.Node | None, index: int) -> yaml.Node | None:
        is_alias = self.check_event(yaml.AliasEvent)
        node = super().compose_node(parent, index)
        if is_alias and node is not None:
            self._written_out += self._size(node)
            if self._written_out > _WRITTEN_OUT:
                raise Unreadable("malformed YAML: its aliases (*name) stand for too much")
        return node

    def _size(self, node: yaml.Node) -> int:
        """How many characters it is about, with every alias in it written out."""
        if node.end_mark is None:  # it is not read to its end
            raise Unreadable("malformed YAML: an alias (*name) that is a part of itself")
        if id(node) not in self._sizes:
            size = 1
            if isinstance(node, yaml.ScalarNode):
                size += len(node.value)
            elif isinstance(node, yaml.SequenceNode):
                size += sum(map(self._size, node.value))
            elif isinstance(node, yaml.MappingNode):
                size += sum(self._size(part) for pair in node.value for part in pair)
            self._sizes[id(node)] = size
        return self._sizes[id(node)]


class NoList(Unreadable):
    """A file that has nothing to say of classes, though it can be read."""


def lists_names(path: Path) -> bool:
    """Whether it has a name in each line; the labels of a picture may be called ``classes.txt`` too."""
    if path.suffix.lower() == ".names":
        return True
    if path.name.lower() != "classes.txt":
        return False
    rows = [cells for line in lines_of(path) if (cells := line.split())]
    return not rows or not all(map(_is_row, rows))


def has_names(path: Path) -> bool:
    return path.suffix.lower() in CONFIGS or lists_names(path)


def read_names(path: Path) -> dict[int, str]:
    """The class names of a ``data.yaml`` or of a list, by index."""
    if path.suffix.lower() not in CONFIGS:
        listed = {index: name for index, line in enumerate(rows_of(path)) if (name := line.strip())}
        if not listed:
            raise Unreadable("it lists no classes")
        return names_in(listed)
    try:
        data: object = yaml.load(text_of(path), Loader=_Config)
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark
        place = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
        raise Unreadable(f"malformed YAML: {exc.problem or 'invalid YAML'}{place}") from exc
    except (yaml.YAMLError, ValueError) as exc:  # a date that is none, a number of thousands of digits
        raise Unreadable(f"malformed YAML: {exc}") from exc
    except RecursionError as exc:
        raise Unreadable("malformed YAML: lists or mappings too deep in each other") from exc
    if not isinstance(data, dict):
        raise Unreadable("not a YOLO config: expected a mapping")
    if "names" not in data:
        raise NoList("the YOLO config has no class names (names)")
    names = data["names"]
    if isinstance(names, list):
        names = dict(enumerate(names))
    if not isinstance(names, dict):
        raise Unreadable("the YOLO config has no class names (names)")
    found = {int(key): str(name) for key, name in names.items() if isinstance(key, int) or _is_index(key)}
    if not found:
        raise Unreadable("the YOLO config is missing class names (names)")
    return names_in(found)


def _is_index(key: object) -> bool:
    return isinstance(key, str) and key.isdecimal() and len(key) < 10


def read(files: list[Path], target: Target) -> Iterator[Reading]:
    """The names of the first config that has them, else of the lists.

    Where there is no such file, numbers are places among the project's classes. Where there is one that cannot
    be read, nobody knows the order, and no label is taken.
    """
    configs = [path for path in files if path.suffix.lower() in CONFIGS]
    lists = [path for path in files if path not in configs and lists_names(path)]
    named: dict[str, dict[int, str]] = {}
    unread: list[str] = []

    def read_order(path: Path, reading: Reading) -> None:
        try:
            found = read_names(path)
        except NoList:
            raise
        except Exception:
            unread.append(reading.filename)
            raise
        reading.kept = len(found)
        if not (path in configs and named):
            named[reading.filename] = found

    yield from each([*configs, *lists], target, read_order)
    first, *others = named or [""]
    names = named.get(first) or dict(enumerate(target.classes))
    for other in others:
        if named[other] != names:
            reading = Reading(other, target, target.names)
            reading.refuse(
                f"its classes are not those of {first} in the same order: no YOLO labels are imported"
            )
            yield reading
            return
    labels = [path for path in files if path not in configs and path not in lists]
    if unread and not named:
        yield from refused(labels, target, f"the order of the classes is not known: {unread[0]} was not read")
        return
    read_labels = partial(_read_labels, names=names)
    yield from each(labels, target.named_after(labels), read_labels, target.names.among(names.values()))


def _read_labels(path: Path, reading: Reading, *, names: Mapping[int, str]) -> None:
    reading.entries, reading.one_of_many = "rows", True
    picture = reading.target.pictures.of_stem(path.name)
    rows = [cells for line in text_of(path).splitlines() if (cells := line.split())]
    if picture is not None and not rows:
        reading.empty.add(picture.image_id)
    for cells in rows:
        if picture is None:
            reading.skip(NO_MATCHING_IMAGE, times=_is_row(cells))
        elif len(cells) < 5 or not cells[0].removeprefix("-").isdecimal():
            reading.skip(MALFORMED)
        elif not _is_index(cells[0]) or (name := names.get(int(cells[0]))) is None:
            reading.skip_unlisted(f"class {cells[0]}")
        else:
            reading.put(name, picture, partial(_shape, kind=reading.target.kind, cells=cells[1:]))


def _is_row(cells: Sequence[str]) -> bool:
    """Whether these are a class and coordinates, rather than words of a text that came with the dataset."""
    return len(cells) >= 5 and cells[0].isdecimal() and all(map(_is_number, cells[1:]))


def _is_number(cell: str) -> bool:
    return cell.lstrip("-+").replace(".", "", 1).replace("e-", "", 1).isdecimal()


def _shape(
    label: str, picture: ImageRecord, *, kind: AnnotationType, cells: Sequence[str]
) -> Annotation | None:
    """What the task's type keeps of a row, whose numbers are fractions of the picture."""
    values = [float(cell) for cell in cells]
    width, height = picture.width, picture.height
    if isinstance(kind, ReadsYolo):
        return kind.from_yolo(label, values, width, height)
    if len(values) == 4:
        cx, cy, w, h = values
        box = BBox((cx - w / 2) * width, (cy - h / 2) * height, w * width, h * height)
        return shapes.kept_by(kind, label, box=box)
    outline = kind.kind is AnnotationKind.POLYGON
    if not outline and len(values) != 8:
        return None
    corners = Polygon.from_flat([v * (height if i % 2 else width) for i, v in enumerate(values)])
    if outline:
        return shapes.kept_by(kind, label, points=corners.points)
    if kind.kind is AnnotationKind.OBBOX:
        upright, rotation = obb_from_corners(list(corners.points))
        return shapes.kept_by(kind, label, box=BBox(*upright), rotation=rotation)
    return shapes.kept_by(kind, label, box=corners.enclosing(label).bbox)
