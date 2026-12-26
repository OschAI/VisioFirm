"""The pictures the browser suites are seeded with."""

import io

import numpy as np
from PIL import Image, ImageDraw


def photo(seed: int) -> bytes:
    """Shapes a detector can actually find, so pre-annotation has something to do."""
    rng = np.random.default_rng(seed)
    img = Image.new("RGB", (640, 480), tuple(rng.integers(180, 240, 3).tolist()))
    d = ImageDraw.Draw(img)
    d.ellipse((80, 90, 300, 310), fill=(200, 40, 40))
    d.rectangle((360, 150, 580, 380), fill=(40, 70, 200))
    b = io.BytesIO()
    img.save(b, format="PNG")
    return b.getvalue()


# The yard's camera: 1.6 m up, tipped down by this much, a 60 degree lens.
YARD_PITCH_DEGREES = 15.0


def yard(seed: int) -> bytes:
    """A tiled floor in perspective up to a wall, so a monocular model has depth and a floor to find."""
    width, height = 640, 480
    focal = width / 2 / np.tan(np.radians(30))
    pitch = np.radians(YARD_PITCH_DEGREES)
    columns, rows = np.meshgrid(np.arange(width), np.arange(height))
    rays = np.stack(
        [(columns - width / 2) / focal, (rows - height / 2) / focal, np.ones((height, width))], -1
    )
    up = np.array([0.0, -np.cos(pitch), -np.sin(pitch)])
    ahead = np.array([0.0, -np.sin(pitch), np.cos(pitch)])
    with np.errstate(divide="ignore"):
        floor = -1.6 / (rays @ up)
        wall = 9.0 / (rays @ ahead)
    on_floor = (floor > 0) & (floor < wall)
    hit = rays * floor[..., None]
    across, along = hit[..., 0], hit @ ahead
    tile = (np.floor(across / 0.6) + np.floor(along / 0.6)) % 2
    shade = np.clip(1.1 - floor / 20, 0.4, 1.0)[..., None]
    floor_rgb = np.where(tile[..., None] > 0, (200, 196, 186), (95, 92, 88)) * shade
    wall_rgb = np.array((176, 184, 196)) * (0.8 + 0.2 * rows[..., None] / height)
    pixels = np.where(on_floor[..., None], floor_rgb, wall_rgb).astype(np.uint8)
    img = Image.fromarray(pixels)
    d = ImageDraw.Draw(img)
    d.rectangle((120, 200, 300, 330), fill=(180, 60, 50))
    d.rectangle((400, 240, 520, 320), fill=(50, 90, 180))
    b = io.BytesIO()
    img.save(b, format="PNG")
    return b.getvalue()
