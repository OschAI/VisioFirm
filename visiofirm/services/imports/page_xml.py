"""Reading PAGE-XML."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Iterator
from contextlib import suppress
from itertools import count
from pathlib import Path

from visiofirm.domain import BBox, Polygon
from visiofirm.errors import ValidationFailed
from visiofirm.services.exports.page_xml import unescaped
from visiofirm.services.imports.reading import Reading, Target, each, refusing, unsaid
from visiofirm.services.imports.report import BAD_GEOMETRY, NO_MATCHING_IMAGE
from visiofirm.services.imports.text_regions import Region, add, shape_of
from visiofirm.services.imports.values import Pair, Unreadable, xml_of
from visiofirm.services.imports.whose import from_file

_GROUP = re.compile(r"(?<![\w-])[\w-]++\s*+\{[^{}]*+\}")  # in time that grows as the text does
_CUSTOM = ("language", "legibility", "script", "granularity", "label")


def _tag(element: ET.Element) -> str:
    """Its name whatever the version of PAGE, which is in the namespace."""
    return element.tag.rsplit("}", 1)[-1]


def _all(element: ET.Element, tag: str) -> list[ET.Element]:
    return [child for child in element.iter() if _tag(child) == tag]


def read(files: list[Path], target: Target) -> Iterator[Reading]:
    return each(files, target.among(_picture_names(path, target.folder) for path in files), _read_page)


def _picture_names(path: Path, folder: Path) -> set[str]:
    with refusing(unsaid):
        return {_picture_name(_page(xml_of(path, "a PAGE-XML file")), path, folder)}
    return set()


def _page(root: ET.Element) -> ET.Element:
    return next(iter(_all(root, "Page")), root)


def _picture_name(page: ET.Element, path: Path, folder: Path) -> str:
    return from_file(path, folder, page.get("imageFilename") or path.name)


def _read_page(path: Path, reading: Reading) -> None:
    root = xml_of(path, "a PAGE-XML file")
    if _tag(root) != "PcGts":
        raise Unreadable(f"not a PAGE-XML file: root element is <{_tag(root)}>")
    page = _page(root)
    picture = reading.target.pictures.find(_picture_name(page, path, reading.target.folder))
    if picture is None:
        reading.skip(NO_MATCHING_IMAGE)
        return
    reading.target.pictures.check_size(picture, page.get("imageWidth"), page.get("imageHeight"))
    given = _places(page)
    places = count(max(given.values(), default=0) + 1)  # of those that the file gives none, after the others
    for element in _all(page, "TextRegion"):
        shape = _shape(element)
        if shape is None:
            reading.skip(BAD_GEOMETRY)
            continue
        order = given.get(element.get("id", "")) or next(places)
        custom = _custom(element)
        meta = {"granularity": "line" if any(_tag(c) == "TextLine" for c in element) else "block"} | custom
        region = Region(shape, _text(element), name=custom.get("label"), order=order, meta=meta)
        add(reading, picture, region)


def _places(page: ET.Element) -> dict[str, int]:
    """The place of each region that has one, from 1."""
    found: dict[str, int] = {}
    for element in _all(page, "RegionRefIndexed"):
        with suppress(ValueError):
            found[element.get("regionRef", "")] = int(element.get("index", "0")) + 1
    return found


def _shape(region: ET.Element) -> BBox | Polygon | None:
    corners = next(iter(_all(region, "Coords")), None)
    points: list[Pair] = []
    for text in (corners.get("points", "") if corners is not None else "").split():
        with suppress(ValueError):
            x, y = text.split(",", 1)
            points.append((float(x), float(y)))
    try:
        return shape_of(points)
    except ValidationFailed:
        return None


def _custom(region: ET.Element) -> dict[str, str]:
    """The "key value;" pairs that VisioFirm writes, behind the ``name {...}`` groups that everybody does."""
    pairs = _GROUP.sub("", region.get("custom", "")).split(";")
    parts = (part.split(None, 1) for part in pairs)
    return {part[0]: unescaped(part[1].strip()) for part in parts if len(part) == 2 and part[0] in _CUSTOM}


def _text(region: ET.Element) -> str:
    """The region's own text, else that of its lines, of its words, or the first there is anywhere in it."""
    if text := _own_text(region):
        return text
    if lines := [text for line in _all(region, "TextLine") if (text := _own_text(line) or _of_words(line))]:
        return "\n".join(lines)
    return _of_words(region) or _first(_all(region, "Unicode"))


def _own_text(element: ET.Element) -> str:
    return _first(u for child in element if _tag(child) == "TextEquiv" for u in child if _tag(u) == "Unicode")


def _of_words(element: ET.Element) -> str:
    return " ".join(text for word in _all(element, "Word") if (text := _own_text(word).strip()))


def _first(elements: Iterable[ET.Element]) -> str:
    return next((e.text for e in elements if e.text and e.text.strip()), "")
