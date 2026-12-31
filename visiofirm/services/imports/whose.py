"""Which of the project's pictures a file of an upload means, by the name that it gives.

The exact name counts first, then what a list of names in the archive says of it, then a name that is the same
but for its suffix, where only one picture has it in the project and in the upload. A name in another case counts
where only one picture fits it, and after the one that is just so. Where more than one could be meant, none is taken.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from copy import copy
from pathlib import Path

from visiofirm.core.pictures import swaps_sides, turn_of
from visiofirm.domain import ImageRecord
from visiofirm.services.imports.report import NO_MATCHING_IMAGE
from visiofirm.services.imports.values import Unreadable, number
from visiofirm.storage import BorrowedFiles

SEVERAL = "several pictures have this name"


class Unsure(Unreadable):
    """More than one picture could be meant."""

    why = SEVERAL


class Absent(Unsure):
    """One picture would fit but for the suffix or the case, and another of the upload is just that one."""

    why = NO_MATCHING_IMAGE


class OnItsSide(Unsure):
    """The file was written for the stored pixels of a picture that is seen turned."""

    why = "the file gives the size of a picture on its side, and it is shown upright (EXIF orientation)"


def base_name(path: str) -> str:
    """The name of a file whose path was written on any system."""
    return Path(path.replace("\\", "/")).name


def from_file(file: Path, folder: Path, picture: str) -> str:
    """The path of a picture in the upload's ``folder``, which ``file`` gives as seen from where it lies itself."""
    return (file.relative_to(folder).parent / picture.replace("\\", "/")).as_posix()


def _stem(path: str) -> str:
    return Path(base_name(path)).stem


def _any_case(name: str) -> str:
    """A name for all that differ only in their case; no file has one with a slash."""
    return f"/{name.lower()}"


def _ways(name: str) -> tuple[str, str]:
    return name, _any_case(name)


class Pictures:
    """The project's pictures, by what files call them."""

    def __init__(
        self,
        records: Iterable[ImageRecord],
        told: Mapping[str, str] | None = None,
        beside: Iterable[str] = (),
    ) -> None:
        """``told`` has what lists of names in the upload say: which picture has which name there.

        ``beside`` are the pictures that lie in the upload.
        """
        self._by_name = {Path(record.path).name: record for record in records}
        self._told = dict(told or {})
        self._told_stems = {Path(name).stem: picture for name, picture in self._told.items()}
        self._alike: dict[str, list[str]] = {}
        """By stem in lower case, the names of the project's pictures and of the upload's."""
        for name in dict.fromkeys([*self._by_name, *map(base_name, beside)]):
            self._alike.setdefault(Path(name).stem.lower(), []).append(name)
        self._stems: Counter[str] = Counter()
        self._names: Counter[str] = Counter()
        self._on_side: dict[str, bool] = {}

    def __bool__(self) -> bool:
        return bool(self._by_name)

    def among(self, files: Iterable[Collection[str]]) -> Pictures:
        """These pictures for files that go by these names, of which no two become one picture.

        Each of ``files`` has what one file, or one picture in a file, is called.
        """
        bound, called = copy(self), [set(names) for names in files]
        bound._stems = Counter(
            stem for names in called for stem in {way for name in names for way in _ways(_stem(name))}
        )
        bound._names = Counter(way for path in set[str]().union(*called) for way in _ways(base_name(path)))
        return bound

    def is_told(self, path: str) -> bool:
        return base_name(path) in self._told

    def named(self, path: str) -> ImageRecord | None:
        """That of this name in any folder, or of the name that a list gives for it, else of it in another case."""
        name = base_name(path)
        record = self._by_name.get(name) or self._by_name.get(self._told.get(name, ""))
        if record is not None:
            if path != name and self._names[name] > 1:
                raise Unsure(f"{SEVERAL}: {path}")
            return record
        if name in self._told:
            return None
        alike = self._alike.get(_stem(name).lower(), [])
        return self._only([other for other in alike if other.lower() == name.lower()], name, self._names)

    def of_stem(self, path: str) -> ImageRecord | None:
        """That of this name but for its suffix, else of it in another case."""
        stem = _stem(path)
        if stem in self._told_stems:
            return self._only([self._told_stems[stem]], stem, self._stems, exact=True)
        alike = self._alike.get(stem.lower(), [])
        same = [name for name in alike if Path(name).stem == stem]
        if any(name in self._by_name for name in same):
            return self._only(same, stem, self._stems, exact=True)
        return self._only(alike, stem, self._stems)

    def check_size(self, record: ImageRecord, width: object, height: object) -> None:
        """Refuse a file that says that the picture is as wide as it is high, where it is stored on its side.

        Its coordinates would land elsewhere. Of a picture that is stored upright such a file mixed the two up.
        """
        try:
            stated = number(width), number(height)
        except ValueError:  # it says nothing
            return
        if record.width != record.height and stated == (record.height, record.width):
            if record.path not in self._on_side:
                with BorrowedFiles() as files:
                    self._on_side[record.path] = swaps_sides(turn_of(files.path(record.path)))
            if self._on_side[record.path]:
                raise OnItsSide(f"{OnItsSide.why}: {base_name(record.path)}")

    def _only(
        self, alike: list[str], name: str, claims: Counter[str], *, exact: bool = False
    ) -> ImageRecord | None:
        """The one of these pictures that the project has; ``claims`` is how many of the upload go by a name."""
        fitting = [other for other in alike if other in self._by_name]
        if not fitting:
            return None
        if len(fitting) > 1:
            raise Unsure(f"{name} fits several images of the project: {', '.join(fitting)}")
        if self._names[fitting[0]] and fitting[0] != name:
            raise Absent(f"{NO_MATCHING_IMAGE}: {name}")
        if claims[name if exact else _any_case(name)] > 1:
            raise Unsure(f"{SEVERAL} in the upload: {name}")
        if len(alike) > 1:
            raise Unsure(f"{SEVERAL} in the upload: {', '.join(alike)}")
        return self._by_name[fitting[0]]

    def find(self, path: str) -> ImageRecord | None:
        """That of this name, else of this name but for its suffix; none if a list says it is another."""
        return self.named(path) or (None if self.is_told(path) else self.of_stem(path))
