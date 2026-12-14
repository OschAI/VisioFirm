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
import zipfile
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

# The grid and Codex chapters pre-annotate a whole project from nothing: street
# scenes the hand-labelling chapters do not use, left unlabelled.
SURVEY_CLASSES = ["car", "person", "bus"]
SURVEY_SIZE = 12

# The assistant chapters: a zip whose COCO file labels all but the last few images,
# so the class balance has something to say and something is left to pre-annotate.
CHAT_SIZE = 16
CHAT_LABELLED = 12
SAMPLES = Path(__file__).parent / "samples"

# The 3D scenes chapter's scan, made here rather than downloaded so it carries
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


def create(
    client: httpx.Client,
    name: str,
    setup_type: str,
    classes: list[str],
    files: list[Path],
    org: str | None = None,
) -> None:
    response = client.post(
        "/projects",
        json={
            "name": name,
            "description": f"{setup_type} example",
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


def survey(root: Path, used: set[str]) -> list[Path]:
    """Unused scenes with a vehicle in them first, then small crowds.

    Every object counts here, however small: the detector finds them, which
    is what the grid chapter shows.
    """
    vehicles: list[Path] = []
    crowds: list[Path] = []
    for split in ("val2017", "train2017"):
        document = json.loads((root / "annotations" / f"instances_{split}.json").read_text())
        names = {c["id"]: c["name"] for c in document["categories"]}
        files = {i["id"]: i["file_name"] for i in document["images"]}
        labels: dict[str, list[str]] = collections.defaultdict(list)
        for annotation in document["annotations"]:
            labels[files[annotation["image_id"]]].append(names[annotation["category_id"]])
        for name, found in sorted(labels.items()):
            path = root / split / name
            if name in used or not path.exists():
                continue
            if {"car", "bus", "truck"} & set(found):
                vehicles.append(path)
            elif found.count("person") >= 2:
                crowds.append(path)
    return (vehicles + crowds)[:SURVEY_SIZE]


def ground_truth(root: Path, paths: list[Path]) -> dict:
    """A COCO file holding the ground truth of ``paths`` and nothing else."""
    wanted = {path.name for path in paths}
    found: dict = {"images": [], "annotations": [], "categories": []}
    for split in sorted({path.parent.name for path in paths}):
        document = json.loads((root / "annotations" / f"instances_{split}.json").read_text())
        ids = {i["id"] for i in document["images"] if i["file_name"] in wanted}
        found["images"] += [i for i in document["images"] if i["id"] in ids]
        found["annotations"] += [
            a for a in document["annotations"] if a["image_id"] in ids and not a["iscrowd"]
        ]
        found["categories"] = document["categories"]
    return found


def chat_zip(root: Path, images: list[Path], target: Path) -> None:
    """What the chat chapter drops on the assistant: images, and a COCO file for most of them."""
    with zipfile.ZipFile(target, "w") as archive:
        for path in images:
            archive.write(path, f"street/{path.name}")
        archive.writestr("street/annotations.json", json.dumps(ground_truth(root, images[:CHAT_LABELLED])))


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
    used = {path.name for path in (*street, *pets)}
    city = survey(root, used)
    create(client, "City Survey", "Bounding Box", SURVEY_CLASSES, city)
    # The project-settings chapter archives, transfers and deletes this one.
    # Visibility and transfer need an organisation, so it lives in one.
    org = client.post("/orgs", json={"name": "Field Team"}).json()["slug"]
    create(client, "Pilot Run", "Bounding Box", ["car", "person"], list(street)[:3], org=org)

    # The types the assistant chapters work on that no earlier chapter opens.
    # One kind of animal per picture, however many of them: a classification label fits it.
    animals = choose(root, SUBJECTS, limit=60, minimum=1)
    single = {path: found[0].label for path, found in animals.items() if len({t.label for t in found}) == 1}
    create(client, "Animal Photos", "Classification", sorted(set(single.values())), list(single))
    create(client, "Harbour", "Oriented Bounding Box", ["boat", "car"], sorted(SAMPLES.glob("aerial_*.jpg")))
    create(client, "Traffic Masks", "Video Segmentation", ["car"], [root / "video.mp4"])
    # Street scenes with vehicles, as the zip's name promises; the same pictures as two other projects.
    chat_zip(root, [*street, *city][:CHAT_SIZE], manifest.parent / "street-cars.zip")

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

    scan = manifest.parent / "scenes" / "showroom.ply"
    scene_objects = showroom(scan)
    print(f"  wrote {scan}")

    manifest.write_text(
        json.dumps(
            {
                "scene_file": str(scan),
                "scene_objects": scene_objects,
                "street_dir": str(staging),
                "street": [p.name for p in street],
                "pets": [p.name for p in pets],
                "depth": [p.name for p in depth],
                # Vehicles first: survey() puts the scenes holding one at the front.
                "survey": [p.name for p in city],
                "chat_zip": str(manifest.parent / "street-cars.zip"),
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
