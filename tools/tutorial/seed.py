"""Makes projects through the API as the page does, and the scan that the 3D chapter opens."""

from __future__ import annotations

import hashlib
from pathlib import Path

import httpx
import numpy as np

# The scan of the scenes chapter, made here rather than downloaded, so it needs
# no licence: crates, a barrel and a table on a tiled floor, kept as a depth
# camera tipped down by SHOWROOM_PITCH saw it, the way RGB-D scans are, so the
# viewer has a floor to stand the view on. Objects: name, centre on the floor
# and size in metres, colour.
SHOWROOM_POINTS = 600_000
SHOWROOM_PITCH = 20.0
SHOWROOM = (
    ("crate", (1.0, 0.7), (0.6, 0.4, 0.5), (178, 118, 64)),
    ("crate", (1.8, -0.4), (0.5, 0.5, 0.45), (160, 104, 58)),
    ("barrel", (0.2, -1.2), (0.5, 0.5, 0.8), (52, 96, 176)),
    ("table", (-1.3, 0.6), (1.2, 0.7, 0.75), (120, 124, 132)),
)


def upload(client: httpx.Client, files: list[Path]) -> str:
    upload_id = client.post("/uploads").json()["upload_id"]
    for index, path in enumerate(files):
        data = path.read_bytes()
        client.put(
            f"/uploads/{upload_id}/chunks",
            files={"chunk": (path.name, data)},
            data={"file_id": f"f{index}", "chunk_index": 0},
        )
        client.post(
            f"/uploads/{upload_id}/files",
            data={
                "file_id": f"f{index}",
                "filename": path.name,
                "total_chunks": 1,
                "checksum": hashlib.md5(data).hexdigest(),
            },
        )
    return upload_id


def create(
    client: httpx.Client,
    name: str,
    setup_type: str,
    classes: list[str],
    files: list[Path],
    org: str | None = None,
    description: str = "",
) -> None:
    response = client.post(
        "/projects",
        json={
            "name": name,
            "description": description,
            "setup_type": setup_type,
            "classes": classes,
            "upload_id": upload(client, files),
            "org": org,
        },
    )
    body = response.json()
    print(
        f"  {response.status_code}  {name:16} {setup_type:18} "
        f"{body.get('image_count', body.get('video_count', 0))} files"
    )


def showroom(target: Path) -> dict[str, list[list[float]]]:
    """Write the chapter's scan as a coloured PLY; return each object's top centre, in the file's frame."""
    import trimesh

    def solid(kind: str, centre: tuple[float, float], size: tuple[float, float, float]) -> trimesh.Trimesh:
        if kind == "barrel":
            shape = trimesh.creation.cylinder(radius=size[0] / 2, height=size[2])
        elif kind == "table":
            top = trimesh.creation.box(extents=(size[0], size[1], 0.05))
            top.apply_translation((0, 0, size[2] / 2 - 0.025))
            legs = [
                trimesh.creation.box(extents=(0.05, 0.05, size[2] - 0.05)).apply_translation(
                    (sx * (size[0] / 2 - 0.05), sy * (size[1] / 2 - 0.05), -0.025)
                )
                for sx in (-1, 1)
                for sy in (-1, 1)
            ]
            shape = trimesh.util.concatenate([top, *legs])
        else:
            shape = trimesh.creation.box(extents=size)
        return shape.apply_translation((*centre, size[2] / 2))

    rng = np.random.default_rng(7)
    floor_count = SHOWROOM_POINTS // 2
    floor = np.c_[rng.uniform((-3, -2.5), (3, 2.5), (floor_count, 2)), np.zeros(floor_count)]
    tiles = (np.floor(floor[:, 0] / 0.5) + np.floor(floor[:, 1] / 0.5)) % 2
    parts = [floor]
    colours = [np.where(tiles[:, None] > 0, (205, 200, 190), (150, 146, 140))]
    for name, centre, size, colour in SHOWROOM:
        mesh = solid(name, centre, size)
        points, _ = trimesh.sample.sample_surface(
            mesh, SHOWROOM_POINTS // 2 // len(SHOWROOM), seed=len(parts)
        )
        parts.append(points)
        colours.append(np.clip(np.array(colour) * rng.uniform(0.85, 1.1, (len(points), 1)), 0, 255))
    pitch = np.radians(SHOWROOM_PITCH)
    tip = np.array([(1, 0, 0), (0, np.cos(pitch), -np.sin(pitch)), (0, np.sin(pitch), np.cos(pitch))])
    to_camera = tip @ np.array([(0, -1, 0), (0, 0, -1), (1, 0, 0)])
    points = np.concatenate(parts) @ to_camera.T
    rgba = np.c_[np.concatenate(colours), np.full(len(points), 255)].astype(np.uint8)
    target.parent.mkdir(parents=True, exist_ok=True)
    trimesh.PointCloud(points, colors=rgba).export(target)
    tops: dict[str, list[list[float]]] = {}
    for name, centre, size, _ in SHOWROOM:
        tops.setdefault(name, []).append((to_camera @ np.array([*centre, size[2]])).round(4).tolist())
    return tops
