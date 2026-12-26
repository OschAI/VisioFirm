"""Draw an image with its annotations, for a model (or a person) to look at.

Each annotation is drawn with its id, so a reviewer can say "#14 is a cyclist,
not a person" and the agent can act on exactly that row. Human annotations are
solid, predictions are thinner and carry their confidence. The image is
downscaled to ``max_side`` -- the token cost of an image for a vision model
grows with its size -- and can be cropped to zoom on a region.
"""

from __future__ import annotations

import colorsys
import contextlib
import hashlib
import io
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont

from visiofirm.annotypes import polyline
from visiofirm.annotypes.coordinates import point_of, points_of
from visiofirm.core.pictures import read_rgb
from visiofirm.domain import Annotation, AnnotationKind, BBox
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.projects import AnnotationStyleConfig
from visiofirm.services import semantic

Colour = tuple[int, int, int]
Place = tuple[float, float]
Shown = tuple[int, int, int, int]


def colour(label: str) -> Colour:
    """A stable, saturated colour per class name."""
    hue = int(hashlib.md5(label.encode(), usedforsecurity=False).hexdigest()[:6], 16) / 0xFFFFFF
    r, g, b = colorsys.hsv_to_rgb(hue, 0.85, 1.0)
    return int(r * 255), int(g * 255), int(b * 255)


def _palette(style: Mapping[str, object] | None) -> dict[str, Colour]:
    """The line colours a project's annotation layout sets, per class (``""``: every class),
    so the model sees the colours it was asked to set."""
    config = AnnotationStyleConfig.model_validate(style or {})
    chosen = {label: c.stroke_color for label, c in config.classes.items()} | {
        "": config.defaults.stroke_color
    }
    palette: dict[str, Colour] = {}
    for label, value in chosen.items():
        # A colour the canvas understands and PIL does not keeps the default one.
        with contextlib.suppress(ValueError):
            if value:
                palette[label] = ImageColor.getrgb(value)[:3]
    return palette


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in ("DejaVuSans-Bold.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


@dataclass(frozen=True, slots=True)
class _Canvas:
    """The part of the picture that is shown, at the size it is shown, being drawn on."""

    picture: Image.Image
    draw: ImageDraw.ImageDraw
    # What of the image is shown, for masks, which cover all of it.
    shown: Shown
    scale: float
    width: int
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont

    @classmethod
    def of(cls, path: str, max_side: int, crop: Sequence[float] | None) -> _Canvas:
        picture = read_rgb(path)
        shown = (0, 0, *picture.size) if crop is None else _within(crop, picture.size)
        if crop is not None:
            picture = picture.crop(shown)
        scale = min(1.0, max(64, min(int(max_side), 4096)) / max(picture.size))
        if scale < 1.0:
            # No side of a very thin picture shrinks to nothing.
            size = (max(1, round(picture.width * scale)), max(1, round(picture.height * scale)))
            picture = picture.resize(size, Image.Resampling.LANCZOS)
        side = max(picture.size)
        font = _font(max(12, round(side / 55)))
        return cls(picture, ImageDraw.Draw(picture, "RGBA"), shown, scale, max(2, round(side / 400)), font)

    def at(self, x: float, y: float) -> Place:
        return (x - self.shown[0]) * self.scale, (y - self.shown[1]) * self.scale

    def outline(self, one: Annotation, rgb: Colour, stroke: int) -> Place | None:
        """Draw its mask, polygon or box; answer where its tag goes, ``None`` without any."""
        if one.mask is not None and one.box is not None:
            pixels = Image.fromarray(semantic.decode(one.mask).astype(np.uint8) * 255).crop(self.shown)
            covered = pixels.resize(self.picture.size, Image.Resampling.NEAREST)
            alpha = covered.point([0] + [110] * 255)
            self.picture.paste(Image.new("RGB", self.picture.size, rgb), mask=alpha)
            return self.at(one.box.x, one.box.y)
        if one.polygon is not None:
            flat = one.polygon.points
            points = [self.at(x, y) for x, y in zip(flat[0::2], flat[1::2], strict=True)]
            self.draw.polygon(points, outline=(*rgb, 255), fill=(*rgb, 40), width=stroke)
            return _highest(points)
        return None if one.box is None else self.box(one.box, one.rotation, rgb, stroke)

    def box(self, box: BBox, rotation: float | None, rgb: Colour, stroke: int) -> Place:
        x1, y1 = self.at(box.x, box.y)
        x2, y2 = self.at(box.x + box.width, box.y + box.height)
        if not rotation:
            self.draw.rectangle((x1, y1, x2, y2), outline=(*rgb, 255), width=stroke)
            return x1, y1
        cx, cy, hw, hh = (x1 + x2) / 2, (y1 + y2) / 2, (x2 - x1) / 2, (y2 - y1) / 2
        c, s = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
        corners = [
            (cx + dx * c - dy * s, cy + dx * s + dy * c)
            for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))
        ]
        self.draw.polygon(corners, outline=(*rgb, 255), width=stroke)
        return corners[0]

    def places(self, one: Annotation, rgb: Colour, stroke: int) -> Place | None:
        """Draw its joints, line or point; answer where its tag goes, ``None`` without any."""
        if one.kind is AnnotationKind.KEYPOINTS:
            joints = [self.at(x, y) for x, y, seen in points_of(one) if seen > 0]
            for joint in joints:
                self.dot(joint, max(2, stroke + 1), rgb)
            return _highest(joints) if joints else None
        if one.kind is AnnotationKind.POLYLINE:
            line = [self.at(x, y) for x, y in polyline.points_of(one)]
            if len(line) < 2:
                return None
            self.draw.line(line, fill=(*rgb, 255), width=stroke, joint="curve")
            return _highest(line)
        if one.kind is AnnotationKind.POINT:
            place = self.at(*point_of(one))
            self.dot(place, max(3, stroke + 2), rgb)
            return place
        return None

    def dot(self, place: Place, radius: int, rgb: Colour) -> None:
        x, y = place
        around = (x - radius, y - radius, x + radius, y + radius)
        self.draw.ellipse(around, fill=(*rgb, 255), outline=(255, 255, 255, 255), width=1)

    def tag(self, one: Annotation, place: Place, rgb: Colour) -> None:
        text = one.label if one.annotation_id is None else f"#{one.annotation_id} {one.label}"
        if one.is_prediction:
            text += f" {one.confidence:.2f}"
        left, top, right, bottom = self.draw.textbbox((0, 0), text, font=self.font)
        width, height = right - left, bottom - top
        x = min(max(0, place[0]), max(0, self.picture.width - width - 6))
        above = place[1] - height - 6
        y = above if above >= 0 else place[1] + 2
        self.draw.rectangle((x, y, x + width + 6, y + height + 6), fill=(*rgb, 220))
        self.draw.text((x + 3, y + 3 - top), text, fill=(0, 0, 0), font=self.font)


def _within(crop: Sequence[float], size: tuple[int, int]) -> Shown:
    """The whole pixels of a crop that the picture has."""
    if len(crop) != 4:
        raise ValidationFailed("crop is [x, y, width, height]")
    x, y, width, height = (float(v) for v in crop)
    if not all(map(math.isfinite, (x, y, x + width, y + height))):
        raise ValidationFailed("crop needs numbers that are pixels of the image")
    if width <= 0 or height <= 0:
        raise ValidationFailed("crop needs a positive width and height")
    left, top = max(0, int(x)), max(0, int(y))
    right, bottom = min(size[0], int(x + width)), min(size[1], int(y + height))
    if right <= left or bottom <= top:
        raise ValidationFailed("crop lies outside the image")
    return left, top, right, bottom


def _highest(places: Sequence[Place]) -> Place:
    return min(places, key=lambda place: (place[1], place[0]))


def render(
    path: str,
    annotations: Sequence[Annotation],
    *,
    max_side: int = 1024,
    numbered: bool = True,
    crop: Sequence[float] | None = None,
    quality: int = 85,
    style: Mapping[str, object] | None = None,
) -> tuple[bytes, dict[str, float]]:
    """JPEG bytes of the image with ``annotations`` drawn, and the transform used.

    The transform (``scale``, ``offset_x``, ``offset_y``) maps rendered pixels
    back to image pixels: ``image = rendered / scale + offset``.
    """
    canvas = _Canvas.of(path, max_side, crop)
    palette = _palette(style)
    for one in annotations:
        rgb = palette.get(one.label) or palette.get("") or colour(one.label)
        stroke = max(1, canvas.width - 1) if one.is_prediction else canvas.width
        outlined = canvas.outline(one, rgb, stroke)
        placed = canvas.places(one, rgb, stroke)
        place = outlined or placed
        if numbered and place is not None:
            canvas.tag(one, place, rgb)

    buffer = io.BytesIO()
    canvas.picture.save(buffer, format="JPEG", quality=max(30, min(int(quality), 95)))
    return buffer.getvalue(), {
        "scale": canvas.scale,
        "offset_x": float(canvas.shown[0]),
        "offset_y": float(canvas.shown[1]),
        "width": canvas.picture.width,
        "height": canvas.picture.height,
    }
