"""The converted form of a scene: written once, then streamed and measured."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

import numpy as np

from visiofirm.core.arrays import Bytes, Doubles, Floats, Numbers
from visiofirm.core.clouds import SCENE_HEADER, SCENE_MAGIC, SCENE_VERSION, SceneLayout
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Box3D
from visiofirm.errors import NotFound
from visiofirm.services.scenes.levelling import ROTATIONS, turned
from visiofirm.services.scenes.reading import SceneData
from visiofirm.storage import atomic_write

SCENE_DIRECTORY = "scenes"
# Enough to read a room or a street at a glance, and under 3 MB on the wire.
PREVIEW_POINTS = 150_000
# Beyond this many metres from the origin, coordinates are stored as offsets
# from their centre, as float32 cannot hold them.
LARGE_COORDINATE = 10_000.0


@dataclass(frozen=True, slots=True)
class SceneHeader(SceneLayout):
    """A converted scene's header, and the turns between its file's frame and the levelled one."""

    @property
    def up_axis(self) -> str:
        """The file axis taken as up, or ``levelled`` when it was read off a tilted scan."""
        rows = tuple(tuple(self.rotation[i * 3 : i * 3 + 3]) for i in range(3))
        return next((axis for axis, matrix in ROTATIONS.items() if matrix == rows), "levelled")

    def levelled(self, positions: Floats) -> Doubles:
        """Stored points (offsets from the origin) in the levelled frame."""
        turned: Doubles = positions.astype(np.float64) @ self.levelling.T
        return turned

    def levelled_near(self, positions: Floats, at: Doubles, radius: float) -> Doubles:
        """The stored points within ``radius`` of ``at`` (levelled), in the levelled frame.

        Chosen in the stored frame, so only those few are turned.
        """
        stored = self.levelling.T @ at
        return self.levelled(positions[np.linalg.norm(positions - stored, axis=1) <= radius])

    def level_point(self, point: tuple[float, float, float]) -> Doubles:
        """A point in the file's frame, in the levelled frame."""
        turned: Doubles = self.levelling @ (np.asarray(point, dtype=np.float64) - self.origin)
        return turned

    def level_box(self, box: Box3D) -> Box3D:
        """A box in the file's frame, in the levelled frame."""
        return turned(box, self.levelling, -self.levelling @ np.asarray(self.origin))

    def file_box(self, box: Box3D) -> Box3D:
        """A box in the levelled frame, in the file's frame."""
        return turned(box, self.levelling.T, np.asarray(self.origin))


def converted_path(repo: ProjectRepository, image_id: int) -> Path:
    """Where one scene's converted form is kept; keyed by id, like a depth map."""
    return repo.root / SCENE_DIRECTORY / f"{image_id}.vfs"


def failure_path(repo: ProjectRepository, image_id: int) -> Path:
    """Why a scene could not be converted, when it could not."""
    return repo.root / SCENE_DIRECTORY / f"{image_id}.failed"


def _intensity_bytes(values: Numbers) -> Bytes:
    """Intensity scaled to a byte, the brightest percent clipped so one glint does not darken the rest."""
    intensity = values.astype(np.float64)
    low, high = np.percentile(intensity, (1.0, 99.0))
    scaled: Doubles = (intensity - low) * 255.0 / max(high - low, 1e-9)
    return np.clip(np.rint(scaled), 0, 255).astype(np.uint8)


def _write_level(sink: BinaryIO, points: Floats, colours: Bytes | None, intensity: Bytes | None) -> None:
    """One level's arrays, one after the other, padded to four bytes."""
    written = 0
    for array, dtype in ((points, "<f4"), (colours, np.uint8), (intensity, np.uint8)):
        if array is not None:
            written += sink.write(memoryview(np.ascontiguousarray(array, dtype=dtype)))
    sink.write(b"\x00" * (-written % 4))


def write_scene(target: Path, data: SceneData, rotation: Doubles) -> tuple[SceneHeader, Floats, Bytes | None]:
    """Convert ``data`` into ``target``, its view levelled by ``rotation``; return its header and the preview.

    The preview's points (offsets from the origin) and colours come back so a
    caller can draw a thumbnail without reading the file it just wrote.
    """
    low, high = data.points.min(axis=0), data.points.max(axis=0)
    centre = (low + high) / 2
    origin = np.rint(centre) if np.max(np.abs(centre)) > LARGE_COORDINATE else np.zeros(3)
    points = (data.points - origin).astype(np.float32)

    count = len(points)
    preview = min(PREVIEW_POINTS, count)
    chosen = np.sort(np.random.default_rng(0).choice(count, preview, replace=False))
    rest = np.ones(count, dtype=bool)
    rest[chosen] = False
    order = np.concatenate([chosen, np.flatnonzero(rest)])
    points = points[order]
    colours = None if data.colours is None else data.colours[order]
    intensity = None if data.intensity is None else _intensity_bytes(data.intensity)[order]

    faces = None
    if data.faces is not None:
        position = np.empty(count, dtype=np.uint32)
        position[order] = np.arange(count, dtype=np.uint32)
        faces = position[np.asarray(data.faces, dtype=np.int64)]

    header = SceneHeader(
        points=count,
        preview_points=preview,
        faces=0 if faces is None else len(faces),
        has_colour=colours is not None,
        has_intensity=intensity is not None,
        origin=(float(origin[0]), float(origin[1]), float(origin[2])),
        rotation=tuple(float(v) for v in rotation.ravel()),
        bounds_min=(float(low[0]), float(low[1]), float(low[2])),
        bounds_max=(float(high[0]), float(high[1]), float(high[2])),
    )
    # Written aside and renamed, so a viewer never streams half a file.
    with atomic_write(target) as partial, partial.open("wb") as sink:
        sink.write(header.pack())
        for part in (slice(0, preview), slice(preview, count)):
            _write_level(
                sink,
                points[part],
                None if colours is None else colours[part],
                None if intensity is None else intensity[part],
            )
        if faces is not None:
            sink.write(memoryview(np.ascontiguousarray(faces, dtype="<u4")))
    return header, points[:preview], None if colours is None else colours[:preview]


def is_current(path: Path) -> bool:
    """Whether a converted scene is in this version's layout. One an older
    VisioFirm wrote is converted again, from the upload, before it is used; its
    view's up is read off the scan again, and can be changed from there."""
    with path.open("rb") as source:
        head = source.read(8)
    return len(head) == 8 and head[:4] == SCENE_MAGIC and struct.unpack("<I", head[4:])[0] == SCENE_VERSION


def read_header(path: Path) -> SceneHeader:
    try:
        with path.open("rb") as source:
            raw = source.read(SCENE_HEADER.size)
    except FileNotFoundError as exc:
        raise NotFound("The scene has not been converted yet", scene=path.name) from exc
    return SceneHeader.unpack(raw, path.name)


def read_positions(path: Path) -> Floats:
    """Every point of a converted scene, ``(N, 3)`` float32 offsets from its origin."""
    header = read_header(path)
    preview = np.fromfile(path, dtype="<f4", count=header.preview_points * 3, offset=SCENE_HEADER.size)
    rest_offset = SCENE_HEADER.size + header.level_bytes(header.preview_points)
    rest = np.fromfile(
        path, dtype="<f4", count=(header.points - header.preview_points) * 3, offset=rest_offset
    )
    return np.concatenate([preview, rest]).reshape(-1, 3)


def read_preview(path: Path, header: SceneHeader) -> tuple[Floats, Bytes | None]:
    """A converted scene's preview level: its points (offsets from the origin) and their colours."""
    count = header.preview_points
    points = np.fromfile(path, dtype="<f4", count=count * 3, offset=SCENE_HEADER.size).reshape(-1, 3)
    if not header.has_colour:
        return points, None
    colours = np.fromfile(path, dtype=np.uint8, count=count * 3, offset=SCENE_HEADER.size + count * 12)
    return points, colours.reshape(-1, 3)
