"""The pictures of the sample project: a small harbour, drawn here so that none has to be shipped or downloaded.

Every object fills its box exactly, so the box it is drawn in is also its annotation.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image, ImageDraw

from visiofirm.domain import BBox

SIZE = (960, 640)
HORIZON = 300
# Drawn larger and scaled down, which smooths every edge.
_SCALE = 2

Colour = tuple[int, int, int]
Point = tuple[float, float]


@dataclass(frozen=True, slots=True)
class Light:
    """The colours of one time of day."""

    sky: tuple[Colour, Colour]
    sea: tuple[Colour, Colour]
    hill: Colour
    sun: Point


MORNING = Light(
    ((158, 205, 236), (240, 246, 248)), ((92, 160, 190), (38, 102, 140)), (140, 175, 172), (770, 90)
)
NOON = Light(((92, 170, 226), (206, 233, 247)), ((60, 148, 190), (22, 92, 138)), (112, 162, 128), (180, 70))
DUSK = Light(((94, 88, 142), (250, 190, 146)), ((150, 122, 146), (52, 60, 104)), (112, 96, 130), (560, 210))


@dataclass(frozen=True, slots=True)
class Item:
    """One thing in the picture, and how sure the sample's stored suggestions are of it."""

    label: str
    box: BBox
    # None: no suggestion found it, so it is left for the person to draw.
    confidence: float | None = None


@dataclass(frozen=True, slots=True)
class Scene:
    filename: str
    light: Light
    items: tuple[Item, ...]
    # Already checked by a person when the project is made; otherwise its items are suggestions.
    done: bool = False
    clouds: tuple[Point, ...] = ((120, 90), (430, 60), (690, 130))


def boat(x: float, y: float, width: float, height: float, confidence: float | None = None) -> Item:
    return Item("sailboat", BBox(x, y, width, height), confidence)


def buoy(x: float, y: float, size: float, confidence: float | None = None) -> Item:
    return Item("buoy", BBox(x, y, size * 0.6, size), confidence)


def lighthouse(x: float, y: float, height: float, confidence: float | None = None) -> Item:
    return Item("lighthouse", BBox(x, y, height * 0.38, height), confidence)


SCENES: tuple[Scene, ...] = (
    Scene(
        "harbour-1.png",
        MORNING,
        (
            lighthouse(120, 120, 230),
            boat(400, 220, 170, 190, 0.94),
            boat(640, 270, 100, 112, 0.88),
            buoy(300, 430, 90, 0.91),
        ),
    ),
    Scene(
        "harbour-2.png",
        NOON,
        (
            boat(130, 250, 200, 224, 0.96),
            boat(560, 262, 90, 100, 0.83),
            buoy(430, 440, 100, 0.93),
            buoy(740, 400, 70),
        ),
    ),
    Scene(
        "harbour-3.png",
        DUSK,
        (lighthouse(720, 110, 250, 0.95), boat(250, 230, 180, 202, 0.92), buoy(560, 450, 96, 0.86)),
    ),
    Scene(
        "harbour-4.png",
        NOON,
        (lighthouse(650, 130, 220), boat(180, 240, 160, 180), boat(400, 270, 96, 108), buoy(520, 450, 92)),
        done=True,
    ),
    Scene(
        "harbour-5.png",
        MORNING,
        (boat(540, 226, 190, 212), buoy(240, 420, 96), buoy(380, 390, 62)),
        done=True,
    ),
)


class _Canvas:
    """Draws in the picture's own coordinates, on the enlarged image."""

    def __init__(self) -> None:
        self.image = Image.new("RGB", (SIZE[0] * _SCALE, SIZE[1] * _SCALE))
        self._draw = ImageDraw.Draw(self.image)

    def polygon(self, points: list[Point], colour: Colour) -> None:
        self._draw.polygon([(x * _SCALE, y * _SCALE) for x, y in points], fill=colour)

    def ellipse(self, box: tuple[float, float, float, float], colour: Colour) -> None:
        self._draw.ellipse([value * _SCALE for value in box], fill=colour)

    def rectangle(self, x: float, y: float, width: float, height: float, colour: Colour) -> None:
        self.polygon([(x, y), (x + width, y), (x + width, y + height), (x, y + height)], colour)

    def gradient(self, top: int, bottom: int, colours: tuple[Colour, Colour]) -> None:
        first, last = colours
        for row in range(top * _SCALE, bottom * _SCALE):
            share = (row / _SCALE - top) / (bottom - top)
            red, green, blue = (round(a + (b - a) * share) for a, b in zip(first, last, strict=True))
            self._draw.line([(0, row), (SIZE[0] * _SCALE, row)], fill=(red, green, blue))


def _within(box: BBox) -> Callable[[float, float], Point]:
    """Shares of the box, 0 to 1 both ways, as points of the picture."""
    return lambda across, down: (box.x + across * box.width, box.y + down * box.height)


def _sailboat(canvas: _Canvas, box: BBox) -> None:
    at = _within(box)
    canvas.polygon([at(0.45, 0), at(0.48, 0), at(0.48, 0.82), at(0.45, 0.82)], (92, 70, 56))
    canvas.polygon([at(0.51, 0.04), at(0.96, 0.72), at(0.51, 0.72)], (250, 250, 246))
    canvas.polygon([at(0.42, 0.14), at(0.42, 0.72), at(0.08, 0.72)], (232, 112, 82))
    canvas.polygon([at(0, 0.78), at(1, 0.78), at(0.84, 1), at(0.14, 1)], (44, 62, 92))
    canvas.polygon([at(0, 0.78), at(1, 0.78), at(0.97, 0.83), at(0.03, 0.83)], (240, 236, 224))


def _buoy(canvas: _Canvas, box: BBox) -> None:
    at = _within(box)
    canvas.ellipse((*at(0.38, 0), *at(0.62, 0.16)), (255, 214, 92))
    canvas.polygon([at(0.4, 0.12), at(0.6, 0.12), at(0.86, 0.84), at(0.14, 0.84)], (214, 58, 52))
    canvas.polygon([at(0.3, 0.4), at(0.7, 0.4), at(0.77, 0.6), at(0.23, 0.6)], (250, 248, 244))
    canvas.ellipse((*at(0, 0.76), *at(1, 1)), (150, 36, 38))


def _lighthouse(canvas: _Canvas, box: BBox) -> None:
    at = _within(box)
    canvas.ellipse((*at(0, 0.82), *at(1, 1)), (104, 100, 98))
    top, bottom, bands = 0.2, 0.9, 5
    for band in range(bands):
        upper, lower = band / bands, (band + 1) / bands
        # The tower widens towards its foot.
        (a, b), (c, d) = ((0.32 - 0.12 * s, 0.68 + 0.12 * s) for s in (upper, lower))
        up, down = (top + (bottom - top) * s for s in (upper, lower))
        canvas.polygon(
            [at(a, up), at(b, up), at(d, down), at(c, down)], (206, 62, 56) if band % 2 else (250, 248, 242)
        )
    canvas.polygon([at(0.24, 0.17), at(0.76, 0.17), at(0.76, 0.21), at(0.24, 0.21)], (58, 62, 74))
    canvas.polygon([at(0.36, 0.08), at(0.64, 0.08), at(0.64, 0.17), at(0.36, 0.17)], (255, 226, 132))
    canvas.polygon([at(0.5, 0), at(0.72, 0.09), at(0.28, 0.09)], (170, 44, 42))


_DRAWN: dict[str, Callable[[_Canvas, BBox], None]] = {
    "sailboat": _sailboat,
    "buoy": _buoy,
    "lighthouse": _lighthouse,
}
CLASSES: tuple[str, ...] = tuple(_DRAWN)


def draw(scene: Scene) -> Image.Image:
    """The scene's picture, the far things first."""
    canvas, light = _Canvas(), scene.light
    width, height = SIZE
    canvas.gradient(0, HORIZON, light.sky)
    x, y = light.sun
    canvas.ellipse((x - 36, y - 36, x + 36, y + 36), (255, 240, 196))
    for x, y in scene.clouds:
        for across, down, size in ((0, 8, 26), (30, 0, 34), (66, 6, 28)):
            canvas.ellipse(
                (x + across - size, y + down - size * 0.6, x + across + size, y + down + size * 0.6),
                (252, 252, 250),
            )
    for x, reach, rise in ((80, 260, 70), (420, 320, 46), (820, 300, 84)):
        canvas.ellipse((x - reach, HORIZON - rise, x + reach, HORIZON + rise), light.hill)
    canvas.gradient(HORIZON, height, light.sea)
    crest = tuple(min(255, part + 34) for part in light.sea[0])
    for row in range(HORIZON + 24, height, 38):
        for x in range((row * 7) % 90, width, 150):
            canvas.rectangle(x, row, 20 + (row - HORIZON) / 8, 2.5, (crest[0], crest[1], crest[2]))
    for item in sorted(scene.items, key=lambda item: item.box.y + item.box.height):
        _DRAWN[item.label](canvas, item.box)
    return canvas.image.resize(SIZE, Image.Resampling.LANCZOS)
