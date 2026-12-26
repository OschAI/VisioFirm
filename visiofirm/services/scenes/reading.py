"""Scene files as they are uploaded, each read by the library made for its format."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

import numpy as np
from numpy.typing import ArrayLike

from visiofirm.config import VALID_SCENE_EXTENSIONS
from visiofirm.core.arrays import Bytes, Floats, Numbers
from visiofirm.errors import ValidationFailed
from visiofirm.services.scenes.support import require_support

COLOUR_NAMES = (("red", "green", "blue"), ("diffuse_red", "diffuse_green", "diffuse_blue"), ("r", "g", "b"))
INTENSITY_NAMES = ("intensity", "scalar_intensity", "reflectance")


@runtime_checkable
class _WithVertices(Protocol):
    @property
    def vertices(self) -> Numbers: ...


class _WithColours(Protocol):
    @property
    def vertex_colors(self) -> Bytes: ...


class _Textured(Protocol):
    def to_color(self) -> _WithColours: ...


@dataclass(frozen=True, slots=True)
class SceneData:
    """A scene as read from its file, before conversion."""

    points: Floats  # (N, 3) float64, the file's own frame
    colours: Bytes | None = None  # (N, 3) uint8
    intensity: Numbers | None = None  # (N,) any numeric type
    faces: Numbers | None = None  # (F, 3) integer indices into points


def _named(fields: Mapping[str, ArrayLike], names: tuple[str, ...]) -> Numbers | None:
    """The columns called ``names``, case ignored, or None."""
    by_lower = {name.lower(): column for name, column in fields.items()}
    if not all(name in by_lower for name in names):
        return None
    return np.column_stack([by_lower[name] for name in names])


def _as_bytes(colours: Numbers) -> Bytes:
    """RGB in whatever range the file used -- 0..1, 0..255, 0..65535 -- as bytes."""
    values = colours.astype(np.float64)
    peak = float(np.max(values)) if values.size else 0.0
    if peak <= 1.0 and np.issubdtype(colours.dtype, np.floating):
        values = values * 255.0
    elif peak > 255.0:
        values = values / 257.0
    return np.clip(np.rint(values), 0, 255).astype(np.uint8)


def _read_trimesh(path: Path) -> SceneData:
    """PLY, OBJ, glTF, GLB and STL, through trimesh."""
    import trimesh

    loaded = trimesh.load(str(path), process=False)
    geometry = loaded.to_geometry() if isinstance(loaded, trimesh.Scene) else loaded
    if not isinstance(geometry, _WithVertices):
        raise TypeError("it has no points")
    faces = np.asarray(geometry.faces) if isinstance(geometry, trimesh.Trimesh) else None
    # A PLY keeps every vertex property, under any name: RGB-D scans call
    # their colours diffuse_red and so on, and trimesh only maps red/green/blue.
    raw = geometry.metadata.get("_ply_raw")
    if raw is not None:
        # A binary PLY's vertices are a structured array, an ASCII one's a dict of arrays.
        data = raw["vertex"]["data"]
        vertex = data if isinstance(data, dict) else {name: data[name] for name in data.dtype.names or ()}
        colours = next(
            (found for names in COLOUR_NAMES if (found := _named(vertex, names)) is not None), None
        )
        intensity = next(
            (found[:, 0] for name in INTENSITY_NAMES if (found := _named(vertex, (name,))) is not None), None
        )
    else:
        colours, intensity = _visual_colours(geometry), None
    return SceneData(
        points=np.asarray(geometry.vertices, dtype=np.float64),
        colours=None if colours is None else _as_bytes(colours),
        intensity=intensity,
        faces=faces if faces is not None and len(faces) else None,
    )


def _visual_colours(geometry: object) -> Numbers | None:
    """A mesh's or point cloud's colours per vertex; a texture is sampled at each vertex."""
    import trimesh

    if isinstance(geometry, trimesh.PointCloud):
        colours = np.asarray(geometry.colors)
        return colours[:, :3] if len(colours) else None
    if not isinstance(geometry, trimesh.Trimesh) or geometry.visual is None:
        return None
    visual = geometry.visual
    if visual.kind is None:
        return None
    if isinstance(visual, trimesh.visual.TextureVisuals):
        textured: _Textured = visual
        return np.asarray(textured.to_color().vertex_colors)[:, :3]
    return np.asarray(visual.vertex_colors)[:, :3]


def _read_las(path: Path) -> SceneData:
    """LAS and LAZ, through laspy; LAZ decompresses with lazrs."""
    import laspy

    las = laspy.read(str(path))
    dimensions = set(las.point_format.dimension_names)
    colours = None
    if {"red", "green", "blue"} <= dimensions:
        colours = _as_bytes(np.column_stack([las.red, las.green, las.blue]))
    return SceneData(
        points=np.asarray(las.xyz, dtype=np.float64),
        colours=colours,
        intensity=np.asarray(las.intensity) if "intensity" in dimensions else None,
    )


def _read_pcd(path: Path) -> SceneData:
    """PCD in ASCII, binary or LZF-compressed binary, through pypcd4."""
    from pypcd4.pypcd4 import PointCloud

    cloud = PointCloud.from_path(path)
    fields = set(cloud.fields)
    colours = None
    if "rgb" in fields or "rgba" in fields:
        packed = cloud.numpy(("rgb" if "rgb" in fields else "rgba",))
        colours = PointCloud.decode_rgb(packed[:, 0]).astype(np.uint8)
    elif {"r", "g", "b"} <= fields:
        colours = _as_bytes(cloud.numpy(("r", "g", "b")))
    return SceneData(
        points=cloud.numpy(("x", "y", "z")).astype(np.float64),
        colours=colours,
        intensity=cloud.numpy(("intensity",))[:, 0] if "intensity" in fields else None,
    )


def read_scene(path: Path) -> SceneData:
    """Read any supported file, dropping points that are not finite."""
    require_support()
    suffix = path.suffix.lower()
    if suffix not in VALID_SCENE_EXTENSIONS:
        raise ValidationFailed(
            "Not a supported 3D file", file=path.name, supported=sorted(VALID_SCENE_EXTENSIONS)
        )
    try:
        if suffix in (".las", ".laz"):
            data = _read_las(path)
        elif suffix == ".pcd":
            data = _read_pcd(path)
        else:
            data = _read_trimesh(path)
    except Exception as exc:  # each reader fails on a bad file in its own way
        raise ValidationFailed("Could not read the 3D file", file=path.name, reason=str(exc)) from exc
    # An organised cloud marks the pixels its sensor missed with NaN. A
    # mesh's triangles index its vertices, so there they cannot be dropped.
    finite = np.isfinite(data.points).all(axis=1)
    if data.faces is None and not finite.all():
        data = SceneData(
            points=data.points[finite],
            colours=None if data.colours is None else data.colours[finite],
            intensity=None if data.intensity is None else data.intensity[finite],
        )
    if len(data.points) == 0:
        raise ValidationFailed("The 3D file has no points", file=path.name)
    return data
