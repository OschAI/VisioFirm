"""What every OCR engine answers, and what is the same for all: regions, lines from words, reading order."""

from __future__ import annotations

import math
from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass, replace
from statistics import fmean
from typing import Protocol

from PIL import Image

Bounds = tuple[float, float, float, float]
# Around a region, as a share of its shorter side: half the height of a line drawn tight.
REGION_MARGIN = 0.5
_LEAST_SIDE = 1e-3


@dataclass(frozen=True, slots=True)
class TextBox:
    """One piece of text the engine read, in image pixels."""

    text: str
    confidence: float
    # [x, y, width, height] (axis-aligned bounds).
    box: Bounds
    # Four corners, flat [x0, y0, x1, y1, x2, y2, x3, y3].
    polygon: tuple[float, ...]
    rotation: float = 0.0


class TextReader(Protocol):
    name: str

    def read(self, image: Image.Image, *, languages: Sequence[str], granularity: str) -> list[TextBox]:
        """The words, lines or blocks (``granularity``) of an RGB picture."""

    def close(self) -> None: ...


@dataclass(frozen=True, slots=True)
class Word:
    """A word of an engine that tells which line and block it is in."""

    text: str
    confidence: float
    box: Bounds
    line: Hashable
    block: Hashable


def text_box(text: str, confidence: float, corners: Sequence[tuple[float, float]]) -> TextBox | None:
    """A piece of text between its corners, clockwise from its top left; None when there is none."""
    # Collapse whitespace within a line, keeping a block's lines apart.
    text = "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())
    if not text or len(corners) < 2:
        return None
    xs, ys = [x for x, _ in corners], [y for _, y in corners]
    x, y = min(xs), min(ys)
    # Rotation from the top edge, for a turned line.
    (x0, y0), (x1, y1) = corners[:2]
    angle = math.degrees(math.atan2(y1 - y0, x1 - x0))
    if abs(angle) < 0.5 or abs(abs(angle) - 180) < 0.5:
        angle = 0.0
    return TextBox(
        text=text,
        confidence=confidence,
        box=(x, y, max(_LEAST_SIDE, max(xs) - x), max(_LEAST_SIDE, max(ys) - y)),
        polygon=tuple(value for corner in corners for value in corner),
        rotation=angle,
    )


def level_box(text: str, confidence: float, box: Bounds) -> TextBox | None:
    x, y, w, h = box
    return text_box(text, confidence, [(x, y), (x + w, y), (x + w, y + h), (x, y + h)])


def split_words(line: TextBox) -> list[TextBox]:
    """A line's words, each as wide as its share of the characters."""
    words = line.text.split()
    if len(words) <= 1:
        return [line]
    x, y, w, h = line.box
    total = sum(len(word) for word in words) + len(words) - 1
    found: list[TextBox | None] = []
    offset = 0
    for word in words:
        width = max(1.0, w * len(word) / total)
        found.append(level_box(word, line.confidence, (x + w * offset / total, y, width, h)))
        offset += len(word) + 1
    return [piece for piece in found if piece is not None]


def grouped(words: Iterable[Word], granularity: str) -> list[TextBox]:
    """The words themselves, or joined into the lines or blocks they are in."""
    if granularity == "word":
        alone = (level_box(word.text, word.confidence, word.box) for word in words)
        return [box for box in alone if box is not None]
    blocks: dict[Hashable, dict[Hashable, list[Word]]] = {}
    for word in words:
        blocks.setdefault(word.block, {}).setdefault(word.line, []).append(word)
    in_blocks = [
        [box for line in lines.values() if (box := _joined(line, " ")) is not None]
        for lines in blocks.values()
    ]
    if granularity == "block":
        whole = (_joined(lines, "\n") for lines in in_blocks if lines)
        return [box for box in whole if box is not None]
    return [line for lines in in_blocks for line in lines]


def _joined(pieces: Sequence[Word | TextBox], separator: str) -> TextBox | None:
    boxes = [piece.box for piece in pieces]
    x, y = min(box[0] for box in boxes), min(box[1] for box in boxes)
    right, bottom = max(box[0] + box[2] for box in boxes), max(box[1] + box[3] for box in boxes)
    text = separator.join(piece.text for piece in pieces)
    return level_box(text, fmean(piece.confidence for piece in pieces), (x, y, right - x, bottom - y))


def reading_order(boxes: Sequence[TextBox]) -> list[TextBox]:
    """Top to bottom, left to right: rows are bands as tall as the median text box."""
    if not boxes:
        return []
    heights = sorted(b.box[3] for b in boxes)
    band = max(8.0, heights[len(heights) // 2] * 0.6)

    def key(b: TextBox) -> tuple[int, float, float]:
        cy = b.box[1] + b.box[3] / 2
        return (int(cy // band), b.box[0], b.box[1])

    return sorted(boxes, key=key)


def read_text(
    reader: TextReader,
    image: Image.Image,
    *,
    region: Bounds | None = None,
    languages: Sequence[str] = (),
    granularity: str = "line",
) -> list[TextBox]:
    """The text of ``image``, or of ``region`` ([x, y, width, height]) in it, in reading order."""
    if region is None:
        return reading_order(reader.read(image, languages=languages, granularity=granularity))
    x, y, w, h = region
    left, top = max(0.0, x), max(0.0, y)
    right, bottom = min(float(image.width), x + w), min(float(image.height), y + h)
    if round(right) <= round(left) or round(bottom) <= round(top):
        return []
    # The text detectors find nothing in a crop that touches the letters, so
    # they get some of the picture around it. What they read there is not
    # the region's: a neighbouring line has its middle outside.
    margin = REGION_MARGIN * min(right - left, bottom - top)
    crop = (
        max(0, round(left - margin)),
        max(0, round(top - margin)),
        min(image.width, round(right + margin)),
        min(image.height, round(bottom + margin)),
    )
    found = reader.read(image.crop(crop), languages=languages, granularity=granularity)
    return [
        _within(box, (left, top, right, bottom))
        for box in (_shifted(box, crop[0], crop[1]) for box in reading_order(found))
        if left <= box.box[0] + box.box[2] / 2 <= right and top <= box.box[1] + box.box[3] / 2 <= bottom
    ]


def _shifted(b: TextBox, dx: float, dy: float) -> TextBox:
    return replace(
        b,
        box=(b.box[0] + dx, b.box[1] + dy, b.box[2], b.box[3]),
        polygon=tuple(v + (dx if i % 2 == 0 else dy) for i, v in enumerate(b.polygon)),
    )


def _within(b: TextBox, bounds: Bounds) -> TextBox:
    """The box cut to ``bounds`` (left, top, right, bottom), which its middle is in."""
    left, top, right, bottom = bounds
    x, y = max(left, b.box[0]), max(top, b.box[1])
    return replace(
        b,
        box=(
            x,
            y,
            max(_LEAST_SIDE, min(right, b.box[0] + b.box[2]) - x),
            max(_LEAST_SIDE, min(bottom, b.box[1] + b.box[3]) - y),
        ),
        polygon=tuple(
            min(right, max(left, v)) if i % 2 == 0 else min(bottom, max(top, v))
            for i, v in enumerate(b.polygon)
        ),
    )
