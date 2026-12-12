"""Fill a VisioFirm instance with the projects the tutorial recording needs.

    python tools/tutorial/seed.py <base-url> <api-key> <cocosample-dir> <targets.json>

Images come from a COCO sample (`cocosample/`), which matters for more than
realism: COCO ships ground-truth boxes for every one of them, so the recording
can drive the mouse to where the objects actually are. Earlier takes picked
canvas positions as fractions of the viewport and drew boxes around empty
road, which is worse than no demo at all.

This writes `targets.json` alongside the projects: image name -> the objects
in it, in image pixels. `record.mjs` converts those to screen coordinates
through the page's own `toCanvasCoords`, so a box lands on the object at
whatever zoom the canvas happens to be at.

The Bounding Box project is deliberately *not* created here -- chapter one
creates it on camera.
"""

from __future__ import annotations

import collections
import hashlib
import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import cv2
import httpx
import numpy as np

# Objects worth drawing a box around on camera: big enough to see at 720p,
# and nameable without a caption.
STREET = ("person", "car", "bus", "truck", "motorcycle", "bicycle")
# One clear subject is all a single-click segmentation demo needs, so this is
# a wider net than STREET and asks for fewer objects per frame.
SUBJECTS = ("cat", "dog", "bird", "horse", "sheep", "cow", "elephant", "zebra", "giraffe")

# Below this share of the frame an object is a speck, and a box drawn on it
# reads as a mistake.
PROMINENT = 0.015

VIDEO_CLASSES = ["car", "person", "truck"]


@dataclass(frozen=True, slots=True)
class Target:
    """One ground-truth object, in image pixels."""

    label: str
    x: float
    y: float
    width: float
    height: float
    # Where a person would click to segment it: the point deepest inside its
    # outline. The centre of the box can fall on something else -- the cow in
    # front of the giraffe.
    click: tuple[float, float]


def _inside(annotation: dict, width: int, height: int) -> tuple[float, float]:
    """The pixel farthest from the edge of the object's COCO polygons."""
    mask = np.zeros((height, width), np.uint8)
    for polygon in annotation["segmentation"]:
        cv2.fillPoly(mask, [np.array(polygon).reshape(-1, 2).astype(np.int32)], 1)
    distance = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    y, x = np.unravel_index(int(np.argmax(distance)), distance.shape)
    return float(x), float(y)


def _catalogue(root: Path, split: str) -> dict[str, list[Target]]:
    """Ground truth for the images actually present in `split`."""
    document = json.loads((root / "annotations" / f"instances_{split}.json").read_text())
    names = {c["id"]: c["name"] for c in document["categories"]}
    images = {i["id"]: i for i in document["images"]}
    present = {path.name for path in (root / split).glob("*.jpg")}

    found: dict[str, list[Target]] = collections.defaultdict(list)
    for annotation in document["annotations"]:
        if annotation.get("iscrowd") or not isinstance(annotation["segmentation"], list):
            continue
        image = images[annotation["image_id"]]
        if image["file_name"] not in present:
            continue
        if annotation["area"] / (image["width"] * image["height"]) < PROMINENT:
            continue
        x, y, width, height = annotation["bbox"]
        found[image["file_name"]].append(
            Target(
                names[annotation["category_id"]],
                x,
                y,
                width,
                height,
                _inside(annotation, image["width"], image["height"]),
            )
        )
    return found


def choose(root: Path, wanted: tuple[str, ...], limit: int, minimum: int = 2) -> dict[Path, list[Target]]:
    """Images whose prominent objects are all things we are labelling.

    All of them, not merely some: a frame holding one unlabelled elephant
    makes the finished annotation look incomplete on camera. `minimum` is
    lower for the segmentation project, where one clear subject is the point.
    """
    picked: dict[Path, list[Target]] = {}
    for split in ("val2017", "train2017"):
        for name, targets in _catalogue(root, split).items():
            if len(targets) < minimum or not {t.label for t in targets} <= set(wanted):
                continue
            picked[root / split / name] = sorted(targets, key=lambda t: -t.width * t.height)
    # Busiest first: the opening image of a chapter should look like work.
    order = sorted(picked, key=lambda path: -len(picked[path]))[:limit]
    return {path: picked[path] for path in order}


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


def create(client: httpx.Client, name: str, setup_type: str, classes: list[str], files: list[Path]) -> None:
    response = client.post(
        "/projects",
        json={
            "name": name,
            "description": f"{setup_type} example",
            "setup_type": setup_type,
            "classes": classes,
            "upload_id": upload(client, files),
        },
    )
    body = response.json()
    print(
        f"  {response.status_code}  {name:16} {setup_type:18} "
        f"{body.get('image_count', body.get('video_count', 0))} files"
    )


def whole_vehicle(path: Path, found: list[Target]) -> float:
    """Area of the image's largest car or bus clear of the frame's edges, or 0.

    The 3D chapter clicks one: a vehicle cut off by the border gives a
    squeezed box, and a person in a crowd a box on someone's hand.
    """
    from PIL import Image

    with Image.open(path) as image:
        width, height = image.size
    margin = 12
    return max(
        (
            t.width * t.height
            for t in found
            if t.label in ("car", "bus")
            and t.x > margin
            and t.y > margin
            and t.x + t.width < width - margin
            and t.y + t.height < height - margin
        ),
        default=0.0,
    )


def main() -> int:
    base, key, root, manifest = sys.argv[1], sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
    client = httpx.Client(base_url=f"{base}/api/v1", headers={"Authorization": f"Bearer {key}"}, timeout=600)

    street = choose(root, STREET, limit=8)
    pets = choose(root, SUBJECTS, limit=4, minimum=1)
    print(f"  chose {len(street)} street images, {len(pets)} subject images")

    # Chapter one creates the Bounding Box project on camera, so only the
    # projects later chapters open are seeded here.
    subject_classes = sorted({t.label for found in pets.values() for t in found})
    create(
        client, "Animal Shapes", "Segmentation", subject_classes or ["cat"], list(pets) or list(street)[:3]
    )
    depth = sorted(street, key=lambda path: -whole_vehicle(path, street[path]))[:3]
    create(client, "Street Depth", "3D Bounding Box", ["car", "person", "bus"], depth)
    create(client, "Traffic Clip", "Video Detection", VIDEO_CLASSES, [root / "video.mp4"])

    targets = {
        path.name: [
            {"label": t.label, "x": t.x, "y": t.y, "width": t.width, "height": t.height, "click": t.click}
            for t in found
        ]
        for path, found in {**street, **pets}.items()
    }
    # The upload control is a directory picker, so chapter one needs a folder
    # holding exactly the images it is going to upload -- which is also how a
    # viewer would really do it, pointing VisioFirm at a dataset folder.
    staging = manifest.parent / "street-dataset"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    for path in street:
        shutil.copy(path, staging / path.name)

    manifest.write_text(
        json.dumps(
            {
                "street_dir": str(staging),
                "street": [p.name for p in street],
                "pets": [p.name for p in pets],
                "depth": [p.name for p in depth],
                "targets": targets,
            },
            indent=2,
        )
    )
    print(f"  staged {len(street)} images in {staging}")
    print(f"  wrote {manifest} ({len(targets)} images with ground truth)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
