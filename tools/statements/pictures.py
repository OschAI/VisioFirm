"""The files the walk uploads, and shapes to draw on them."""

from __future__ import annotations

import io
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

WIDTH, HEIGHT = 64, 48
CAR: dict[str, object] = {"label": "car", "bbox": [4, 6, 20, 14]}
BUS: dict[str, object] = {"label": "bus", "bbox": [30, 10, 25, 30]}


def picture(seed: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (WIDTH, HEIGHT), (40 * seed % 255, 200, 120)).save(out, format="PNG")
    return out.getvalue()


def pictures(prefix: str, count: int) -> list[tuple[str, tuple[str, bytes]]]:
    return [("files", (f"{prefix}{index}.png", picture(index))) for index in range(count)]


def clip(folder: Path) -> bytes:
    """Ten frames, a second long."""
    path = folder / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"mp4v"), 10.0, (WIDTH, HEIGHT))
    for shade in range(10):
        writer.write(np.full((HEIGHT, WIDTH, 3), 20 * shade, np.uint8))
    writer.release()
    data = path.read_bytes()
    path.unlink()
    return data


def guess(shape: dict[str, object], confidence: float) -> dict[str, object]:
    return {**shape, "confidence": confidence}


def moved(shape: dict[str, object], by: int) -> dict[str, object]:
    x, y, width, height = np.asarray(shape["bbox"]).tolist()
    return {**shape, "bbox": [x + by, y, width, height]}
