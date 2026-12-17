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

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont

from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.errors import ValidationFailed
from visiofirm.schemas import AnnotationStyleConfig
from visiofirm.services import semantic


def colour(label: str) -> tuple[int, int, int]:
    """A stable, saturated colour per class name."""
    hue = int(hashlib.md5(label.encode()).hexdigest()[:6], 16) / 0xFFFFFF  # noqa: S324 - not security
    r, g, b = colorsys.hsv_to_rgb(hue, 0.85, 1.0)
    return int(r * 255), int(g * 255), int(b * 255)


def _palette(style: Mapping[str, object] | None) -> dict[str, tuple[int, int, int]]:
    """The line colours a project's annotation layout sets, per class (``""``: every class),
    so the model sees the colours it was asked to set."""
    config = AnnotationStyleConfig.model_validate(style or {})
    chosen = {label: c.stroke_color for label, c in config.classes.items()} | {
        "": config.defaults.stroke_color
    }
    palette: dict[str, tuple[int, int, int]] = {}
    for label, value in chosen.items():
        # A colour the canvas understands and PIL does not keeps the default one.
        with contextlib.suppress(ValueError):
            if value:
                palette[label] = ImageColor.getrgb(value)[:3]
    return palette


def _font(size: int) -> ImageFont.ImageFont:
    for name in ("DejaVuSans-Bold.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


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
    with Image.open(path) as handle:
        picture = handle.convert("RGB")
    ox = oy = 0.0
    # What of the image is shown, for masks, which cover all of it.
    shown = (0, 0, picture.width, picture.height)
    if crop is not None:
        if len(crop) != 4:
            raise ValidationFailed("crop is [x, y, width, height]")
        x, y, w, h = (float(v) for v in crop)
        if w <= 0 or h <= 0:
            raise ValidationFailed("crop needs a positive width and height")
        box = (
            max(0, int(x)),
            max(0, int(y)),
            min(picture.width, int(x + w)),
            min(picture.height, int(y + h)),
        )
        if box[2] <= box[0] or box[3] <= box[1]:
            raise ValidationFailed("crop lies outside the image")
        picture = picture.crop(box)
        ox, oy = float(box[0]), float(box[1])
        shown = box
    max_side = max(64, min(int(max_side), 4096))
    scale = min(1.0, max_side / max(picture.width, picture.height))
    if scale < 1.0:
        picture = picture.resize((round(picture.width * scale), round(picture.height * scale)), Image.LANCZOS)
    draw = ImageDraw.Draw(picture, "RGBA")
    width = max(2, round(max(picture.size) / 400))
    font = _font(max(12, round(max(picture.size) / 55)))

    def to_canvas(px: float, py: float) -> tuple[float, float]:
        return (px - ox) * scale, (py - oy) * scale

    palette = _palette(style)
    for a in annotations:
        rgb = palette.get(a.label) or palette.get("") or colour(a.label)
        stroke = width if not a.is_prediction else max(1, width - 1)
        tag_point: tuple[float, float] | None = None
        if a.mask is not None and a.box is not None:
            pixels = Image.fromarray(semantic.decode(a.mask).astype(np.uint8) * 255).crop(shown)
            alpha = pixels.resize(picture.size, Image.NEAREST).point(lambda v: 110 if v else 0)
            picture.paste(Image.new("RGB", picture.size, rgb), mask=alpha)
            tag_point = to_canvas(a.box.x, a.box.y)
        elif a.polygon is not None:
            flat = a.polygon.points
            points = [to_canvas(px, py) for px, py in zip(flat[0::2], flat[1::2], strict=True)]
            if len(points) >= 3:
                draw.polygon(points, outline=rgb + (255,), fill=rgb + (40,), width=stroke)
                tag_point = min(points, key=lambda p: (p[1], p[0]))
        elif a.box is not None:
            x1, y1 = to_canvas(a.box.x, a.box.y)
            x2, y2 = to_canvas(a.box.x + a.box.width, a.box.y + a.box.height)
            if a.rotation:
                cx, cy, hw, hh = (x1 + x2) / 2, (y1 + y2) / 2, (x2 - x1) / 2, (y2 - y1) / 2
                c, s = math.cos(math.radians(a.rotation)), math.sin(math.radians(a.rotation))
                corners = [
                    (cx + dx * c - dy * s, cy + dx * s + dy * c)
                    for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))
                ]
                draw.polygon(corners, outline=rgb + (255,), width=stroke)
                tag_point = corners[0]
            else:
                draw.rectangle((x1, y1, x2, y2), outline=rgb + (255,), width=stroke)
                tag_point = (x1, y1)
        if a.kind is AnnotationKind.KEYPOINTS:
            from visiofirm.annotypes.keypoints import points_of

            joints = [to_canvas(x, y) for x, y, v in points_of(a) if v > 0]
            for jx, jy in joints:
                radius = max(2, stroke + 1)
                draw.ellipse(
                    (jx - radius, jy - radius, jx + radius, jy + radius),
                    fill=rgb + (255,),
                    outline=(255, 255, 255, 255),
                )
            if joints and tag_point is None:
                tag_point = min(joints, key=lambda point: (point[1], point[0]))
        elif a.kind is AnnotationKind.POLYLINE:
            from visiofirm.annotypes.polyline import points_of as polyline_points

            line = [to_canvas(x, y) for x, y in polyline_points(a)]
            if len(line) >= 2:
                draw.line(line, fill=rgb + (255,), width=stroke, joint="curve")
                if tag_point is None:
                    tag_point = min(line, key=lambda point: (point[1], point[0]))
        elif a.kind is AnnotationKind.POINT:
            from visiofirm.annotypes.point import point_of

            px, py = point_of(a)
            cx, cy = to_canvas(px, py)
            radius = max(3, stroke + 2)
            draw.ellipse(
                (cx - radius, cy - radius, cx + radius, cy + radius),
                fill=rgb + (255,),
                outline=(255, 255, 255, 255),
                width=1,
            )
            if tag_point is None:
                tag_point = (cx, cy)
        if tag_point is None or not numbered:
            continue
        text = f"#{a.annotation_id} {a.label}" if a.annotation_id is not None else a.label
        if a.is_prediction:
            text += f" {a.confidence:.2f}"
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        tw, th = right - left, bottom - top
        tx = min(max(0, tag_point[0]), max(0, picture.width - tw - 6))
        ty = tag_point[1] - th - 6 if tag_point[1] - th - 6 >= 0 else tag_point[1] + 2
        draw.rectangle((tx, ty, tx + tw + 6, ty + th + 6), fill=rgb + (220,))
        draw.text((tx + 3, ty + 3 - top), text, fill=(0, 0, 0), font=font)

    buffer = io.BytesIO()
    picture.save(buffer, format="JPEG", quality=max(30, min(int(quality), 95)))
    return buffer.getvalue(), {
        "scale": scale,
        "offset_x": ox,
        "offset_y": oy,
        "width": picture.width,
        "height": picture.height,
    }
