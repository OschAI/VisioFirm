"""What an install answers about its data, asked the same way of 1.6.1 and of this version.

Runs on both: only the 1.6.1 REST API is used, and nothing of ``visiofirm`` is
imported. ``generate.py`` records the answers in ``install.zip``; the
upgrade test asks again after migrating.
"""

from __future__ import annotations

import hashlib
import io
import json
import random
import re
import zipfile
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from PIL import Image

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

JSON = dict[str, "JSON"] | list["JSON"] | str | int | float | bool | None

# Every format 1.6.1 writes for each preset.
FORMATS: dict[str, tuple[str, ...]] = {
    "Bounding Box": ("COCO", "YOLO", "PASCAL_VOC", "CSV", "MASK"),
    "Oriented Bounding Box": ("CSV", "YOLO"),
    "Segmentation": ("COCO", "YOLO", "MASK"),
    "Classification": ("CSV",),
    "Video Detection": ("COCO_VIDEO", "MOT"),
    "Video Segmentation": ("COCO_VIDEO", "COCO_SEG_VIDEO", "MASK_SEQUENCE", "MASK_VIDEO"),
    "3D Bounding Box": ("KITTI_3D", "NUSCENES", "CSV"),
    "3D Scene": ("KITTI_3D", "NUSCENES"),
    "Semantic Segmentation": ("MASK", "COCO"),
}
# When the archive was made, which no two exports share.
_STAMP = re.compile(r'"(date_created|date_captured)": *"[^"]*"|"year": *\d+')
# The same two in a data.yaml, and their values the day of the recording, whose hashes are of those.
_YAML_STAMP = re.compile(r"^( +(date_created|year): ).*$", re.MULTILINE)
_RECORDED = {"date_created": "'2026-12-17'", "year": "2026"}


def get(client: TestClient, path: str, **params: str | int | bool) -> JSON:
    """An answer, without its etag: an opaque mark of the content, spelled as each version likes."""
    response = client.get(path, params=params)
    assert response.status_code == 200, f"{path}: {response.status_code} {response.text[:300]}"
    found = response.json()
    if isinstance(found, dict):
        found.pop("etag", None)
    return found


def observe(client: TestClient) -> dict[str, JSON]:
    """The install as its owner sees it."""
    orgs = get(client, "/orgs")
    return {
        "me": get(client, "/me"),
        "preferences": get(client, "/me/preferences"),
        "tokens": get(client, "/me/tokens"),
        "orgs": {
            o["slug"]: {
                "org": o,
                "members": get(client, f"/orgs/{o['slug']}/members"),
                "invitations": None if o["personal"] else get(client, f"/orgs/{o['slug']}/invitations"),
            }
            for o in orgs
        },
        "audit": sorted(entry["action"] for entry in get(client, "/admin/audit")),
        "projects": {p["name"]: _project(client, p["name"]) for p in get(client, "/projects")},
    }


def _project(client: TestClient, name: str) -> dict[str, JSON]:
    at = f"/projects/{name}"
    detail = get(client, at)
    commits = get(client, f"{at}/versions/commits")
    videos = get(client, f"{at}/videos")
    filenames = [] if videos else [image["filename"] for image in get(client, f"{at}/images")]
    return {
        "detail": detail,
        "settings": get(client, f"{at}/settings"),
        "guide": get(client, f"{at}/guide"),
        "statistics": get(client, f"{at}/statistics"),
        "balance": get(client, f"{at}/class-balance"),
        "counts": get(client, f"{at}/images/counts"),
        "page": get(client, f"{at}/images/page"),
        "flags": get(client, f"{at}/flags", open=False),
        "annotations": {
            f: get(client, f"{at}/images/{f.replace('#', '%23')}/annotations") for f in filenames
        },
        "videos": [
            {
                "video": video,
                "frames": get(client, f"{at}/videos/{video['id']}/frames"),
                "annotations": get(client, f"{at}/videos/{video['id']}/annotations"),
            }
            for video in videos
        ],
        "versions": get(client, f"{at}/versions"),
        "refs": get(client, f"{at}/versions/refs"),
        "commits": [get(client, f"{at}/versions/commits/{c['sha']}") for c in commits],
        "uncommitted": get(client, f"{at}/versions/diff"),
        "exports": {
            f"{fmt}@{ref}": _export(client, at, fmt, ref)
            for fmt in FORMATS[detail["setup_type"]]
            for ref in ("main", "v1")
        },
    }


def _export(client: TestClient, at: str, fmt: str, ref: str) -> dict[str, str]:
    """Each member of the archive and its hash; an encoded video, whose bytes the encoder decides, by name."""
    body = {"format": fmt, "split_choices": ["train"], "split_ratios": {"train": 100}}
    random.seed(0)  # the splits are drawn at random
    response = client.post(f"{at}/exports", json=body if ref == "main" else {**body, "ref": ref})
    if response.status_code == 400:
        return {"refused": response.json()["detail"]}
    assert response.status_code == 200, f"{at} {fmt}@{ref}: {response.text[:300]}"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return {name: _digest(name, archive.read(name)) for name in sorted(archive.namelist())}


def pixels(png: bytes) -> bytes:
    """What an image shows, without its encoding: the same pixels compress differently on each system."""
    with Image.open(io.BytesIO(png)) as image:
        return repr((image.mode, image.size, image.getpalette())).encode() + image.tobytes()


def _digest(name: str, data: bytes) -> str:
    suffix = PurePosixPath(name).suffix
    if suffix in (".mp4", ".avi"):
        return "video"
    if suffix == ".png":
        data = pixels(data)
    if suffix == ".yaml":
        data = _YAML_STAMP.sub(lambda m: m[1] + _RECORDED[m[2]], data.decode()).encode()
    if suffix == ".json":
        data = json.dumps(json.loads(_STAMP.sub('"stamp": 0', data.decode())), sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()[:16]
