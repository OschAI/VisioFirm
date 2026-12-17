"""3D scenes: point clouds and meshes, converted once into what the browser draws.

A ``3D Scene`` project annotates imported 3D data directly. Each scene is an
``image`` row whose file is the original upload (PLY, PCD, LAS/LAZ, OBJ, glTF,
GLB or STL), so annotations, review and export work as they do for
photographs. The original is never sent to the browser: it is read once, on
the server, by the library made for its format, and written as a ``.vfs`` file
beside the project:

* a 112-byte header (:data:`HEADER`): counts, flags, the origin, the turn
  that levels the view, and the bounds;
* the **preview level**: :data:`PREVIEW_POINTS` points sampled uniformly at
  random, each as three float32 coordinates, then RGB bytes and an intensity
  byte when the source has them;
* the **rest** of the points, in the same layout;
* a mesh's triangles, as uint32 indices into the points in that order.

The browser draws the preview as soon as its bytes have arrived and the full
scene when the rest has, from one streamed response, and hands the arrays to
``Float32Array`` and ``Uint8Array`` without parsing anything.

A scene keeps its file's coordinates: its points, and every box drawn in it,
are in the file's own frame, so what is exported lands on the original data.
Only the view is turned. The header holds the rotation into a *levelled*
frame whose -y is up, VisioFirm's box frame (:class:`visiofirm.domain.Box3D`):
the viewer stands its camera on that up, and boxes are fitted in that frame
and turned back. Unless the importer names the axis, up is read off the scan
itself (:func:`estimated_up`): the floor and every tabletop share one normal,
and the floor is the densest plane at an end of it. A scan with no such floor
-- one object, a facade -- falls back on its format's convention
(:data:`DEFAULT_UP`). The guess can be changed or flipped later without
converting again: only the header changes (:func:`set_up`).

Points are stored as float32 offsets from an ``origin`` kept in float64, which
is zero unless the file is georeferenced: float32 has a resolution of half a
metre at four million metres.
"""

from __future__ import annotations

import importlib.util
import logging
import struct
import warnings
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

import numpy as np

from visiofirm.config import VALID_SCENE_EXTENSIONS
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Box3D, ImageRecord, SceneUp, UpAxis
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.storage import atomic_write

if TYPE_CHECKING:
    from visiofirm.services.jobs import Job, JobBackend

logger = logging.getLogger(__name__)

SCENE_DIRECTORY = "scenes"

# What the ``scenes`` extra installs, by the module each reader imports.
REQUIRED_MODULES = ("trimesh", "laspy", "pypcd4", "scipy")
INSTALL_HINT = "pip install 'visiofirm[scenes]'"

# Enough to read a room or a street at a glance, and under 3 MB on the wire.
PREVIEW_POINTS = 150_000

MAGIC = b"VFSC"
VERSION = 2
# magic, version, points, preview points, faces, flags, origin (float64 x3),
# rotation (float32 3x3, row-major), bounds min and max (float32 x3), padding.
HEADER = struct.Struct("<4sIIIII3d9f3f3f4x")
FLAG_COLOUR = 1
FLAG_INTENSITY = 2

# Turns a file's coordinates into the levelled frame, whose up is -y. "+z" is what
# lidar, surveying and CAD write, and maps the way KITTI's velodyne-to-camera
# convention does; "+y" is glTF's rule and what most OBJ files follow; "-y" is
# a camera frame (OpenCV, RGB-D scans), already the box frame.
ROTATIONS: dict[str, tuple[tuple[float, float, float], ...]] = {
    "+z": ((0.0, -1.0, 0.0), (0.0, 0.0, -1.0), (1.0, 0.0, 0.0)),
    "+y": ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, -1.0)),
    "-y": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
}
DEFAULT_UP: dict[str, str] = {
    ".ply": "+z",
    ".pcd": "+z",
    ".las": "+z",
    ".laz": "+z",
    ".stl": "+z",
    ".obj": "+y",
    ".glb": "+y",
    ".gltf": "+y",
}
# Up is read off at most this many points, each with this many neighbours.
UP_SAMPLE = 40_000
UP_NEIGHBOURS = 16
# What flipping up does to the levelled frame: half a turn about its x axis.
FLIP = np.diag([1.0, -1.0, -1.0])
# A point is on a plane when its neighbourhood is this flat: the smallest
# eigenvalue's share of the three.
UP_FLATNESS = 0.01
# Normals within this many degrees of one another are the same direction.
UP_SPREAD_DEGREES = 8.0
UP_CANDIDATES = 256
# The horizontal surfaces must outnumber the next family of planes (walls) by
# this much, or the scan has no clear floor and its format's convention holds.
UP_DOMINANCE = 3.0
# Each end of the scan along the normal, as a share of its span, where the
# floor (dense) and the ceiling (rarely scanned) are looked for.
UP_END_SHARE = 0.03
# An estimate this close to a format's axis is that axis, exactly.
UP_SNAP_DEGREES = 10.0
# With a rough up known beforehand -- a photograph's camera is held about
# level -- only planes within this many degrees of it can be the floor.
UP_PRIOR_DEGREES = 50.0
# Beyond this many metres from the origin, coordinates are stored as offsets
# from their centre, as float32 cannot hold them.
LARGE_COORDINATE = 10_000.0

COLOUR_NAMES = (("red", "green", "blue"), ("diffuse_red", "diffuse_green", "diffuse_blue"), ("r", "g", "b"))
INTENSITY_NAMES = ("intensity", "scalar_intensity", "reflectance")

BACKGROUND = (26, 19, 17)  # the viewer's #11131a, in OpenCV's BGR


def missing_modules() -> list[str]:
    """What the ``scenes`` extra would add, of what is not installed."""
    return [name for name in REQUIRED_MODULES if importlib.util.find_spec(name) is None]


def require_support() -> None:
    missing = missing_modules()
    if missing:
        raise ValidationFailed("3D scenes need the 'scenes' extra", missing=missing, hint=INSTALL_HINT)


@dataclass(frozen=True, slots=True)
class SceneData:
    """A scene as read from its file, before conversion."""

    points: np.ndarray  # (N, 3) float64, the file's own frame
    colours: np.ndarray | None = None  # (N, 3) uint8
    intensity: np.ndarray | None = None  # (N,) any numeric type
    faces: np.ndarray | None = None  # (F, 3) integer indices into points


@dataclass(frozen=True, slots=True)
class SceneHeader:
    """What a converted scene's header says, and where its arrays start."""

    points: int
    preview_points: int
    faces: int
    has_colour: bool
    has_intensity: bool
    origin: tuple[float, float, float]  # what the stored points are offsets from
    rotation: tuple[float, ...]  # 3x3, row-major: levelled = rotation @ (file - origin)
    bounds_min: tuple[float, float, float]  # in the file's frame
    bounds_max: tuple[float, float, float]

    def level_bytes(self, count: int) -> int:
        """The bytes one level of ``count`` points takes, padded to four."""
        size = count * (12 + 3 * self.has_colour + self.has_intensity)
        return -(-size // 4) * 4

    @property
    def size(self) -> int:
        """The whole file's size."""
        rest = self.points - self.preview_points
        return HEADER.size + self.level_bytes(self.preview_points) + self.level_bytes(rest) + self.faces * 12

    @property
    def up_axis(self) -> str:
        """The file axis taken as up, or ``levelled`` when it was read off a tilted scan."""
        rows = tuple(tuple(self.rotation[i * 3 : i * 3 + 3]) for i in range(3))
        return next((axis for axis, matrix in ROTATIONS.items() if matrix == rows), "levelled")

    @property
    def levelling(self) -> np.ndarray:
        return np.asarray(self.rotation, dtype=np.float64).reshape(3, 3)

    def levelled(self, positions: np.ndarray) -> np.ndarray:
        """Stored points (offsets from the origin) in the levelled frame."""
        return positions.astype(np.float64) @ self.levelling.T

    def levelled_near(self, positions: np.ndarray, at: np.ndarray, radius: float) -> np.ndarray:
        """The stored points within ``radius`` of ``at`` (levelled), in the levelled frame.

        Chosen in the stored frame, so only those few are turned.
        """
        stored = self.levelling.T @ at
        return self.levelled(positions[np.linalg.norm(positions - stored, axis=1) <= radius])

    def level_point(self, point: tuple[float, float, float]) -> np.ndarray:
        """A point in the file's frame, in the levelled frame."""
        return self.levelling @ (np.asarray(point, dtype=np.float64) - self.origin)

    def file_point(self, point: np.ndarray) -> np.ndarray:
        """A point in the levelled frame, in the file's frame."""
        return self.levelling.T @ point + self.origin

    def level_box(self, box: Box3D) -> Box3D:
        """A box in the file's frame, in the levelled frame."""
        return turned(box, self.levelling, -self.levelling @ np.asarray(self.origin))

    def file_box(self, box: Box3D) -> Box3D:
        """A box in the levelled frame, in the file's frame."""
        return turned(box, self.levelling.T, np.asarray(self.origin))


def turned(box: Box3D, rotation: np.ndarray, shift: np.ndarray) -> Box3D:
    """``box`` in another frame, whose coordinates are ``rotation @ p + shift``."""
    from scipy.spatial.transform import Rotation

    centre = rotation @ np.array([box.cx, box.cy, box.cz]) + shift
    # Box3D's rotation is Ry(yaw) Rx(pitch) Rz(roll): intrinsic Y-X-Z. A box
    # standing in a +z-up file is pitched a right angle in its frame, where
    # yaw and roll are one turn: scipy puts it all in yaw, exactly, and warns.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", "Gimbal lock", UserWarning)
        yaw, pitch, roll = Rotation.from_matrix(rotation @ np.array(box.rotation())).as_euler("YXZ")
    return replace(
        box,
        cx=float(centre[0]),
        cy=float(centre[1]),
        cz=float(centre[2]),
        yaw=float(yaw),
        pitch=float(pitch),
        roll=float(roll),
    )


# ------------------------------------------------------------------- reading
def _named(fields: np.ndarray | dict[str, np.ndarray], names: tuple[str, ...]) -> np.ndarray | None:
    """The columns called ``names``, case ignored, or None.

    trimesh hands a binary PLY's vertices over as a structured array and an
    ASCII one's as a dict of arrays.
    """
    columns = (
        fields if isinstance(fields, dict) else {name: fields[name] for name in fields.dtype.names or ()}
    )
    by_lower = {name.lower(): column for name, column in columns.items()}
    if not all(name in by_lower for name in names):
        return None
    return np.column_stack([by_lower[name] for name in names])


def _as_bytes(colours: np.ndarray) -> np.ndarray:
    """RGB in whatever range the file used -- 0..1, 0..255, 0..65535 -- as bytes."""
    values = colours.astype(np.float64)
    peak = float(values.max()) if values.size else 0.0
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
    faces = np.asarray(geometry.faces) if isinstance(geometry, trimesh.Trimesh) else None
    # A PLY keeps every vertex property, under any name: RGB-D scans call
    # their colours diffuse_red and so on, and trimesh only maps red/green/blue.
    raw = geometry.metadata.get("_ply_raw")
    if raw is not None:
        vertex = raw["vertex"]["data"]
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


def _visual_colours(geometry: object) -> np.ndarray | None:
    """A mesh's or point cloud's colours per vertex; a texture is sampled at each vertex."""
    import trimesh

    if isinstance(geometry, trimesh.PointCloud):
        colours = np.asarray(geometry.colors)
        return colours[:, :3] if len(colours) else None
    if not isinstance(geometry, trimesh.Trimesh) or geometry.visual.kind is None:
        return None
    visual = geometry.visual
    if isinstance(visual, trimesh.visual.TextureVisuals):
        visual = visual.to_color()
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
    from pypcd4 import PointCloud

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
    except Exception as exc:  # noqa: BLE001 - each reader fails on a bad file in its own way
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


# ------------------------------------------------------------- converting
def converted_path(repo: ProjectRepository, image_id: int) -> Path:
    """Where one scene's converted form is kept; keyed by id, like a depth map."""
    return repo.root / SCENE_DIRECTORY / f"{image_id}.vfs"


def failure_path(repo: ProjectRepository, image_id: int) -> Path:
    """Why a scene could not be converted, when it could not."""
    return repo.root / SCENE_DIRECTORY / f"{image_id}.failed"


def _intensity_bytes(values: np.ndarray) -> np.ndarray:
    """Intensity scaled to a byte, the brightest percent clipped so one glint does not darken the rest."""
    values = values.astype(np.float64)
    low, high = np.percentile(values, (1.0, 99.0))
    return np.clip(np.rint((values - low) * 255.0 / max(high - low, 1e-9)), 0, 255).astype(np.uint8)


def _write_level(
    sink: BinaryIO, points: np.ndarray, colours: np.ndarray | None, intensity: np.ndarray | None
) -> None:
    """One level's arrays, one after the other, padded to four bytes."""
    written = 0
    for array, dtype in ((points, "<f4"), (colours, np.uint8), (intensity, np.uint8)):
        if array is not None:
            written += sink.write(memoryview(np.ascontiguousarray(array, dtype=dtype)))
    sink.write(b"\x00" * (-written % 4))


def estimated_up(points: np.ndarray, prior: np.ndarray | None = None) -> np.ndarray | None:
    """The scan's up, in its own frame, from its horizontal surfaces; None if it has no clear floor.

    Each point's normal is its neighbourhood's flattest direction. The most
    common direction among flat points is the vertical when the floor and the
    tabletops outnumber the walls, and the floor, the densest plane at one end
    along it, says which way is up.

    A ``prior`` -- a photograph's camera up -- settles both questions instead:
    the vertical is the most common direction within :data:`UP_PRIOR_DEGREES`
    of it, however much wall the picture holds, and up is its side.
    """
    from scipy.spatial import cKDTree

    rng = np.random.default_rng(0)
    sample = points[rng.choice(len(points), min(len(points), UP_SAMPLE), replace=False)]
    if len(sample) <= UP_NEIGHBOURS:
        return None
    _, neighbours = cKDTree(sample).query(sample, k=UP_NEIGHBOURS)
    around = sample[neighbours] - sample[neighbours].mean(axis=1, keepdims=True)
    values, vectors = np.linalg.eigh(np.einsum("nki,nkj->nij", around, around))
    flat = values[:, 0] < UP_FLATNESS * values.sum(axis=1)
    normals = vectors[flat, :, 0]
    if prior is not None:
        normals = normals[np.abs(normals @ prior) > np.cos(np.radians(UP_PRIOR_DEGREES))]
    if len(normals) < UP_CANDIDATES:
        return None
    same = np.cos(np.radians(UP_SPREAD_DEGREES))
    candidates = normals[rng.choice(len(normals), UP_CANDIDATES, replace=False)]
    agreeing = np.abs(normals @ candidates.T) > same
    best = int(agreeing.sum(axis=0).argmax())
    members = normals[agreeing[:, best]]
    vertical = np.linalg.eigh(members.T @ members)[1][:, 2]
    if prior is not None:
        return vertical if vertical @ prior > 0 else -vertical
    # The next family -- walls, mostly -- among what is well away from the vertical.
    across = np.cos(np.radians(30.0))
    rest = normals[np.abs(normals @ vertical) < across]
    picks = candidates[np.abs(candidates @ vertical) < across]
    second = (
        int((np.abs(rest @ picks.T) > same).sum(axis=0).max(initial=0)) if len(rest) and len(picks) else 0
    )
    if len(members) < UP_DOMINANCE * second:
        return None
    heights = points @ vertical
    low, high = np.percentile(heights, (0.5, 99.5))
    end = UP_END_SHARE * (high - low)
    floor_low = np.count_nonzero(heights < low + end) >= np.count_nonzero(heights > high - end)
    return vertical if floor_low else -vertical


def rotation_for(points: np.ndarray, suffix: str, up_axis: UpAxis) -> np.ndarray:
    """The rotation from a file's frame into the levelled frame, whose up is -y."""
    if up_axis != "auto":
        return np.asarray(ROTATIONS[up_axis], dtype=np.float64)
    up = estimated_up(points)
    if up is None:
        return np.asarray(ROTATIONS[DEFAULT_UP.get(suffix, "+z")], dtype=np.float64)
    return levelled_on(up)


def levelled_on(up: np.ndarray, snap_degrees: float = UP_SNAP_DEGREES) -> np.ndarray:
    """The rotation into the levelled frame that stands a cloud on ``up``, a unit vector in its frame.

    An ``up`` within ``snap_degrees`` of one of :data:`ROTATIONS` is taken
    as that axis exactly.
    """
    from scipy.spatial.transform import Rotation

    box_up = np.array([0.0, -1.0, 0.0])
    # The format's own axis when the scan agrees with one; otherwise the
    # nearest of them, tipped by the least turn that levels the floor.
    nearest = np.asarray(max(ROTATIONS.values(), key=lambda rows: float(np.asarray(rows) @ up @ box_up)))
    turned = nearest @ up
    if np.degrees(np.arccos(np.clip(turned @ box_up, -1.0, 1.0))) <= snap_degrees:
        return nearest
    return Rotation.align_vectors(box_up[None], turned[None])[0].as_matrix() @ nearest


def write_scene(
    target: Path, data: SceneData, rotation: np.ndarray
) -> tuple[SceneHeader, np.ndarray, np.ndarray | None]:
    """Convert ``data`` into ``target``, its view levelled by ``rotation``; return its header and the preview.

    The preview's points (offsets from the origin) and colours come back so a
    caller can draw a thumbnail without reading the file it just wrote.
    """
    low, high = data.points.min(axis=0), data.points.max(axis=0)
    centre = (low + high) / 2
    origin = np.rint(centre) if np.abs(centre).max() > LARGE_COORDINATE else np.zeros(3)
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
        sink.write(_packed(header))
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


def _packed(header: SceneHeader) -> bytes:
    flags = FLAG_COLOUR * header.has_colour | FLAG_INTENSITY * header.has_intensity
    return HEADER.pack(
        MAGIC,
        VERSION,
        header.points,
        header.preview_points,
        header.faces,
        flags,
        *header.origin,
        *header.rotation,
        *header.bounds_min,
        *header.bounds_max,
    )


def is_current(path: Path) -> bool:
    """Whether a converted scene is in this version's layout. One an older
    VisioFirm wrote is converted again, from the upload, before it is used; its
    view's up is read off the scan again, and can be changed from there."""
    with path.open("rb") as source:
        head = source.read(8)
    return len(head) == 8 and head[:4] == MAGIC and struct.unpack("<I", head[4:])[0] == VERSION


def current_path(repo: ProjectRepository, image_id: int) -> Path:
    """A scene's converted file, converting it now when it is missing or from an older version."""
    path = converted_path(repo, image_id)
    if not path.is_file() or not is_current(path):
        convert(repo, image_id)
    return path


def read_header(path: Path) -> SceneHeader:
    try:
        with path.open("rb") as source:
            raw = source.read(HEADER.size)
    except FileNotFoundError as exc:
        raise NotFound("The scene has not been converted yet", scene=path.name) from exc
    return parse_header(raw, path.name)


def parse_header(raw: bytes, name: str) -> SceneHeader:
    """The header a converted scene starts with; ``name`` is for the refusals."""
    if len(raw) < HEADER.size:
        raise ValidationFailed("Truncated scene file", scene=name)
    magic, version, points, preview, faces, flags, *rest = HEADER.unpack_from(raw)
    if magic != MAGIC or version != VERSION:
        raise ValidationFailed("Not a converted scene of this version", scene=name)
    return SceneHeader(
        points=points,
        preview_points=preview,
        faces=faces,
        has_colour=bool(flags & FLAG_COLOUR),
        has_intensity=bool(flags & FLAG_INTENSITY),
        origin=(rest[0], rest[1], rest[2]),
        rotation=tuple(rest[3:12]),
        bounds_min=(rest[12], rest[13], rest[14]),
        bounds_max=(rest[15], rest[16], rest[17]),
    )


def read_positions(path: Path) -> np.ndarray:
    """Every point of a converted scene, ``(N, 3)`` float32 offsets from its origin."""
    header = read_header(path)
    preview = np.fromfile(path, dtype="<f4", count=header.preview_points * 3, offset=HEADER.size)
    rest_offset = HEADER.size + header.level_bytes(header.preview_points)
    rest = np.fromfile(
        path, dtype="<f4", count=(header.points - header.preview_points) * 3, offset=rest_offset
    )
    return np.concatenate([preview, rest]).reshape(-1, 3)


def read_preview(path: Path, header: SceneHeader) -> tuple[np.ndarray, np.ndarray | None]:
    """A converted scene's preview level: its points (offsets from the origin) and their colours."""
    count = header.preview_points
    points = np.fromfile(path, dtype="<f4", count=count * 3, offset=HEADER.size).reshape(-1, 3)
    if not header.has_colour:
        return points, None
    colours = np.fromfile(path, dtype=np.uint8, count=count * 3, offset=HEADER.size + count * 12)
    return points, colours.reshape(-1, 3)


def require_scene(repo: ProjectRepository, filename: str) -> ImageRecord:
    """One of a 3D Scene project's scenes."""
    if not repo.setup_type.is_scene:
        raise ValidationFailed("Only a 3D Scene project has scenes", project=repo.folder)
    return repo.require_image(repo.image_path(filename))


def require_photographs(repo: ProjectRepository) -> None:
    """Refuse a 3D Scene project where an image model is asked to look: its files are not pictures."""
    if repo.setup_type.is_scene:
        raise ValidationFailed(
            "Image models do not run on 3D scenes: use view_scene, scene_box and fit_scene_box",
            project=repo.folder,
        )


def scene_points(repo: ProjectRepository, filename: str) -> tuple[ImageRecord, SceneHeader, np.ndarray]:
    """A scene, its header and its stored points (offsets from the origin, in the file's frame)."""
    image = require_scene(repo, filename)
    converted = current_path(repo, image.image_id)
    return image, read_header(converted), read_positions(converted)


# ------------------------------------------------------------- pictures
@dataclass(frozen=True, slots=True)
class TopView:
    """A picture of a scene from above, and how its pixels map back to metres.

    Looking down the levelled frame's +y, so +x runs right and +z runs up the
    picture: ``x = left + column / scale`` and ``z = top - row / scale``.
    """

    image: np.ndarray  # (H, W, 3) uint8, BGR
    scale: float  # pixels per metre
    left: float
    top: float

    def pixel(self, x: float, z: float) -> tuple[int, int]:
        return round((x - self.left) * self.scale), round((self.top - z) * self.scale)


def top_view(points: np.ndarray, colours: np.ndarray | None, side: int) -> TopView:
    """The scene from above, each pixel the colour of its highest point.

    Without colours a point is coloured by its height, on the same ramp the
    viewer uses for "colour by height".
    """
    import cv2

    if colours is None:
        height = -points[:, 1]
        span = max(float(np.ptp(height)), 1e-6)
        ramp = np.rint((height - height.min()) * 255.0 / span).astype(np.uint8)
        bgr = cv2.applyColorMap(ramp.reshape(-1, 1), cv2.COLORMAP_TURBO).reshape(-1, 3)
    else:
        bgr = colours[:, ::-1]
    low = points[:, [0, 2]].min(axis=0)
    high = points[:, [0, 2]].max(axis=0)
    scale = (side - 1) / max(float((high - low).max()), 1e-6)
    width = int((high[0] - low[0]) * scale) + 1
    height_px = int((high[1] - low[1]) * scale) + 1
    columns = ((points[:, 0] - low[0]) * scale).astype(np.int64)
    rows = ((high[1] - points[:, 2]) * scale).astype(np.int64)
    pixel = rows * width + columns
    # Sorted by pixel, then by y: +y is down, so the highest point comes first.
    order = np.lexsort((points[:, 1], pixel))
    first = np.unique(pixel[order], return_index=True)[1]
    canvas = np.empty((height_px * width, 3), dtype=np.uint8)
    canvas[:] = BACKGROUND
    canvas[pixel[order][first]] = bgr[order][first]
    return TopView(canvas.reshape(height_px, width, 3), scale, float(low[0]), float(high[1]))


def draw_boxes(view: TopView, boxes: list[tuple[str, Box3D, tuple[int, int, int]]]) -> np.ndarray:
    """``view`` with each box's footprint outlined and captioned, for a model to read."""
    import cv2

    image = view.image.copy()
    for caption, box, colour in boxes:
        footprint = np.array([view.pixel(x, z) for x, _, z in box.corners()[:4]], dtype=np.int32)
        cv2.polylines(image, [footprint], isClosed=True, color=colour, thickness=2)
        anchor = footprint.min(axis=0)
        cv2.putText(
            image,
            caption,
            (int(anchor[0]), max(12, int(anchor[1]) - 4)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            colour,
            1,
            cv2.LINE_AA,
        )
    return image


def write_thumbnail(target: Path, points: np.ndarray, colours: np.ndarray | None) -> None:
    """The grid's preview of a scene: the view from above, as the image grid's WebP."""
    from PIL import Image

    from visiofirm.api.v1.media import THUMBNAIL_SIDE

    view = top_view(points, colours, THUMBNAIL_SIDE)
    with atomic_write(target) as partial:
        Image.fromarray(view.image[:, :, ::-1]).save(partial, format="WEBP", quality=80, method=4)


def _note_failure(failed: Path, message: str) -> None:
    failed.parent.mkdir(parents=True, exist_ok=True)
    failed.write_text(message, encoding="utf-8")


def convert(repo: ProjectRepository, image_id: int, up_axis: UpAxis = "auto") -> SceneHeader:
    """Convert one scene of ``repo`` and draw its thumbnail.

    A conversion that fails, however it fails, leaves a note saying why,
    which the viewer shows instead of asking for a conversion again.
    """
    from visiofirm.storage import local_path, thumbnail_path

    image = repo.require_image_by_id(image_id)
    source = Path(local_path(image.path))
    failed = failure_path(repo, image_id)
    require_support()
    try:
        data = read_scene(source)
        rotation = rotation_for(data.points, source.suffix.lower(), up_axis)
        header, preview, colours = write_scene(converted_path(repo, image_id), data, rotation)
        write_thumbnail(thumbnail_path(repo, image_id), header.levelled(preview), colours)
    except ValidationFailed as exc:
        reason = exc.context.get("reason")
        _note_failure(failed, f"{exc.detail}: {reason}" if reason else exc.detail)
        raise
    except Exception as exc:
        # A file that reads but does not hold together (faces past its
        # vertices, say), a full disk, too little memory: the same note.
        _note_failure(failed, f"Could not convert this scene: {type(exc).__name__}: {exc}")
        raise
    failed.unlink(missing_ok=True)
    logger.info("Converted %s: %d points, %d faces", source.name, header.points, header.faces)
    return header


def set_up(repo: ProjectRepository, image_id: int, up: SceneUp) -> SceneHeader:
    """Level a converted scene's view on another up, or flip it; only its header changes.

    Its points and boxes stay where they are, in the file's frame.
    """
    from visiofirm.storage import thumbnail_path

    path = current_path(repo, image_id)
    header = read_header(path)
    if up == "flip":
        rotation = FLIP @ header.levelling
    else:
        suffix = Path(repo.require_image_by_id(image_id).path).suffix.lower()
        rotation = rotation_for(read_positions(path), suffix, up)
    header = replace(header, rotation=tuple(float(v) for v in rotation.ravel()))
    with path.open("r+b") as sink:
        sink.write(_packed(header))
    preview, colours = read_preview(path, header)
    write_thumbnail(thumbnail_path(repo, image_id), header.levelled(preview), colours)
    return header


def job_key(repo: ProjectRepository, image_id: int) -> str:
    """One conversion per scene, so the viewer can follow its own."""
    return f"scene:{repo.folder}:{image_id}"


def schedule(jobs: JobBackend, repo: ProjectRepository, image_id: int, up_axis: UpAxis = "auto") -> Job:
    """Convert a scene in the background; a queue worker takes it when there is one."""
    from visiofirm.services.tasks import convert_scene

    payload: dict[str, str | int] = {"project": repo.folder, "image_id": image_id, "up_axis": up_axis}
    failure_path(repo, image_id).unlink(missing_ok=True)
    return jobs.submit(
        "scene",
        job_key(repo, image_id),
        lambda handle: convert_scene(handle, payload),
        payload=payload,
        project=repo.folder,
    )
