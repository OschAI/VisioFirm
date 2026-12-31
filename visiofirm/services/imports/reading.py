"""What a reader is told of the project, and what it gives: objects by picture, and what it could not use.

A reader stores nothing. It yields a :class:`Reading` per file.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

from visiofirm.annotypes import AnnotationType
from visiofirm.annotypes.coordinates import points_of
from visiofirm.annotypes.point import PointGeometry
from visiofirm.core.fields import ClassSchema
from visiofirm.domain import Annotation, AnnotationKind, ImageRecord
from visiofirm.errors import ValidationFailed
from visiofirm.services.imports.attributes import with_values
from visiofirm.services.imports.names import NameMatcher
from visiofirm.services.imports.report import (
    BAD_GEOMETRY,
    NO_CLASS,
    NO_GEOMETRY,
    NO_MATCHING_IMAGE,
    Report,
    named_together,
)
from visiofirm.services.imports.values import Unreadable, is_text, is_within_reach
from visiofirm.services.imports.whose import Pictures, Unsure

logger = logging.getLogger(__name__)

_TEXTS = {".json", ".names", ".txt", ".yaml", ".yml"}  # XML says itself what it is in


# What a reader may raise for a file that nobody thought of.
_FAULTS = (
    ArithmeticError,
    AttributeError,
    LookupError,
    MemoryError,
    OSError,
    RecursionError,
    TypeError,
    ValidationFailed,
    ValueError,
)


@contextmanager
def refusing(refuse: Callable[[str], None]) -> Iterator[None]:
    """The one place where a fault in reading a file ends: ``refuse`` is told of it, in words for people."""
    try:
        yield
    except Unreadable as exc:
        refuse(str(exc))
    except _FAULTS as exc:
        logger.warning("A file of annotations could not be read", exc_info=exc)
        said = exc.detail if isinstance(exc, ValidationFailed) else str(exc)
        refuse(f"could not be read ({type(exc).__name__}: {said:.100})")


def unsaid(_reason: str) -> None:
    """For a first look at files, whose faults are told when they are read."""


@dataclass(frozen=True, slots=True)
class Target:
    """The project's task that files are read for, and the folder they are in."""

    folder: Path
    kind: AnnotationType
    classes: list[str]
    schemas: Mapping[str, ClassSchema]
    names: NameMatcher
    pictures: Pictures

    def among(self, files: Iterable[Collection[str]]) -> Target:
        """For files that call the pictures so, see :meth:`Pictures.among`."""
        return replace(self, pictures=self.pictures.among(files))

    def named_after(self, files: Iterable[Path]) -> Target:
        """For files of labels that are called as their pictures."""
        return self.among({str(path)} for path in files)


Shape = Callable[[str, ImageRecord], Annotation | None]


@dataclass(slots=True)
class Reading:
    """One file as it was read."""

    filename: str
    target: Target
    labels: NameMatcher
    """Which of the project's classes the file's are."""
    refused: str = ""
    """Why nothing of the file is used."""
    found: dict[int, list[Annotation]] = field(default_factory=dict)
    empty: set[int] = field(default_factory=set)
    """Images that the file says have nothing on them."""
    kept: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    """How many entries were left out, by reason."""
    unlisted: dict[str, int] = field(default_factory=dict)
    """How many entries were left out by the name of their class, which the project has not."""
    left_out: dict[str, int] = field(default_factory=dict)
    """How often a part of an entry was left out, by reason."""
    unsure: dict[str, dict[str, int]] = field(default_factory=dict)
    """How many entries were left out as their picture is not sure: by the reason and its name in the file."""
    notes: list[str] = field(default_factory=list)
    unnamed: int = 0
    """How many texts were given the project's first class, for want of one of their own."""
    entries: str = "annotations"
    captions: bool = False
    one_of_many: bool = False
    """Whether the format has a file per picture, so that people are told once of all that could not be used."""

    def skip_unlisted(self, name: str | None) -> None:
        """Leave out an entry whose class is none of the project's, and remember what it is called."""
        self.skip(NO_CLASS)
        if name and (told := name.strip()):
            self.unlisted[told] = self.unlisted.get(told, 0) + 1

    def skip(self, reason: str, times: int = 1) -> None:
        if times:
            self.skipped[reason] = self.skipped.get(reason, 0) + times

    def picture(
        self,
        name: str,
        find: Callable[[str], ImageRecord | None],
        times: int = 1,
        size: tuple[object, object] = (None, None),
    ) -> ImageRecord | None:
        """What ``find`` gives for the name; its ``times`` entries are left out when there is none, and counted.

        ``size`` is the width and height that the file gives the picture, if it does.
        """
        try:
            record = find(name)
            if record is not None:
                self.target.pictures.check_size(record, *size)
        except Unsure as exc:
            self.skip(exc.why, times)
            if times:
                names = self.unsure.setdefault(exc.why, {})
                names[name] = names.get(name, 0) + times
            return None
        if record is None:
            self.skip(NO_MATCHING_IMAGE, times)
        return record

    def refuse(self, reason: str) -> None:
        self.refused = reason
        self.found.clear()
        self.empty.clear()

    def leave_out(self, reason: str, times: int = 1) -> None:
        if times:
            self.left_out[reason] = self.left_out.get(reason, 0) + times

    def add(self, record: ImageRecord, annotation: Annotation) -> bool:
        if not _is_placed(annotation):
            self.skip(BAD_GEOMETRY)
            return False
        self.found.setdefault(record.image_id, []).append(annotation)
        self.kept += 1
        return True

    def put(self, name: str | None, record: ImageRecord | None, shape: Shape, values: object = None) -> bool:
        """Add an object of the class ``name`` if the project has that class and its picture."""
        label = self.labels.match(name)
        if not label:
            self.skip_unlisted(name)
            return False
        if record is None:
            self.skip(NO_MATCHING_IMAGE)
            return False
        try:
            annotation = shape(label, record)
            if annotation is not None:
                schema = self.target.schemas.get(label)
                annotation = with_values(annotation, values, schema, self.leave_out)
        except (TypeError, ValueError, ValidationFailed):
            self.skip(BAD_GEOMETRY)
            return False
        if annotation is None:
            self.skip(NO_GEOMETRY)
            return False
        return self.add(record, annotation)


def _is_placed(annotation: Annotation) -> bool:
    """Whether every coordinate is a number, and one that a picture can have."""
    values = [annotation.rotation]
    if annotation.box is not None:
        values += annotation.box.xywh
    if annotation.polygon is not None:
        values += annotation.polygon.points
    if annotation.kind is AnnotationKind.KEYPOINTS:
        values += [value for x, y, _seen in points_of(annotation) for value in (x, y)]
    if annotation.kind is AnnotationKind.POINT:
        try:
            point = PointGeometry.model_validate_json(annotation.geometry or "")
        except ValueError:  # JSON has no word for what is not a number
            return False
        values += (point.x, point.y)
    return is_within_reach(values)


Reader = Callable[[list[Path], Target], Iterator[Reading]]


def each(
    files: Iterable[Path],
    target: Target,
    read: Callable[[Path, Reading], None],
    labels: NameMatcher | None = None,
) -> Iterator[Reading]:
    """The files read one after the other; one that cannot be read does not stop the others."""
    for path in files:
        reading = Reading(path.relative_to(target.folder).as_posix(), target, labels or target.names)
        with refusing(reading.refuse):
            read(path, reading)
        if not reading.refused and path.suffix.lower() in _TEXTS and not is_text(path):
            reading.notes.append("the file is not UTF-8: characters that could not be read were replaced")
        yield reading


def refused(files: Iterable[Path], target: Target, reason: str) -> Iterator[Reading]:
    """The files as they are told when none of them is used, all together."""
    if names := [path.relative_to(target.folder).as_posix() for path in files]:
        yield Reading(named_together(names), target, target.names, refused=reason)


def tell(reading: Reading, report: Report) -> None:
    """Report what of the file was not used."""
    if reading.refused:
        report.refused(reading.filename, reading.refused)
        return
    report.skipped(
        reading.filename,
        reading.skipped,
        reading.kept,
        entries=reading.entries,
        captions=reading.captions,
        one_of_many=reading.one_of_many,
    )
    report.left_out(reading.filename, reading.left_out)
    for name, count in reading.unlisted.items():
        report.unlisted.setdefault(name, Counter())[reading.filename] += count
    if reading.unnamed:
        report.unnamed[reading.filename] = reading.unnamed
    for why, names in reading.unsure.items():
        count = sum(names.values())
        left_out = "annotation" if count == 1 else "annotations"
        report.noted(
            reading.filename, f"{count:,} {left_out} left out, as {why}: {named_together(list(names))}"
        )
    for note in reading.notes:
        report.noted(reading.filename, note)
