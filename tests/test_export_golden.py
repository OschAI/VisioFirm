"""Every export of every preset, byte for byte, against the files 1.6.1 wrote.

Written before the annotation-type registry replaced the fixed project types,
so a refactor that moves export routing from the setup type to the project's
tasks cannot change one byte a single-task project produces. Each preset is
seeded with the same objects, then every format it may be written as is built
and each archive member hashed. ``tests/golden/exports.json`` holds those
hashes as 1.6.1 produced them.

What is normalised, because it was never stable between two runs anyway:
- the date a COCO file is stamped with (the clock is frozen);
- the order of a random split (the generator is seeded);
- a copy of an input file (a source image, video or scene), recorded by its
  name, because the bytes of a synthetic video depend on the local encoder;
- a video the exporter encodes itself, recorded by its name for the same reason;
- a database image id (COCO's image ids, the CSV ``image_id`` column), which
  depends on what else the database holds: it becomes the image's place in
  the project, and a JSON member is hashed in canonical form.

Run with ``VF_UPDATE_GOLDEN=1`` to rewrite the file, which a change of export
format must do on purpose and say so in the CHANGELOG.
"""

from __future__ import annotations

import datetime as _datetime
import hashlib
import io
import json
import os
import platform
import random
import uuid
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest
from conftest import ensure_organisation
from PIL import Image
from v161.observe import pixels

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import (
    Annotation,
    AnnotationKind,
    BBox,
    Box3D,
    Mask,
    Polygon,
    SetupType,
    VideoRecord,
)
from visiofirm.exporter import VFExporter

GOLDEN = Path(__file__).parent / "golden" / "exports.json"
WIDTH, HEIGHT = 64, 48
_ENCODED = (".mp4", ".avi")
# Members written otherwise than by 1.6.1 on purpose, with their hash now. Each differs only in
# COCO's ``area``: what the polygon encloses, where 1.6.1 wrote that of the rectangle around it.
_VIDEO_AREA = "2bee3544e969b90ab8084ff4e5df7d2878503d9d3803f12eabf8f12fe9fd71e9"
INTENDED = {
    "Segmentation/COCO": {
        "annotations/instances_train.json": "5d0716b20446bbe119e8b989f46898d132fc31dcf2f407096db83a805d14d47f"
    },
    "Video Segmentation/COCO_VIDEO": {"annotations/coco_video.json": _VIDEO_AREA},
    "Video Segmentation/COCO_SEG_VIDEO": {"annotations/coco_video.json": _VIDEO_AREA},
}


class _FrozenClock(_datetime.datetime):
    @classmethod
    def now(cls, tz: _datetime.tzinfo | None = None) -> _FrozenClock:
        return cls(2026, 1, 2, 3, 4, 5, tzinfo=tz)


@dataclass(frozen=True)
class Case:
    preset: SetupType
    format: str
    options: tuple[tuple[str, object], ...] = ()

    @property
    def key(self) -> str:
        suffix = "".join(f"+{name}={value}" for name, value in self.options)
        return f"{self.preset.value}/{self.format}{suffix}"


_SPLITS = (("split_choices", ("train", "val")), ("split_ratios", (("train", 50), ("val", 50))))

CASES = [
    *(Case(SetupType.BOUNDING_BOX, f) for f in ("COCO", "YOLO", "PASCAL_VOC", "CSV", "MASK")),
    Case(SetupType.BOUNDING_BOX, "COCO", _SPLITS),
    Case(SetupType.ORIENTED_BOUNDING_BOX, "CSV"),
    Case(SetupType.ORIENTED_BOUNDING_BOX, "YOLO"),
    *(Case(SetupType.SEGMENTATION, f) for f in ("COCO", "YOLO", "MASK")),
    Case(SetupType.CLASSIFICATION, "CSV"),
    Case(SetupType.CLASSIFICATION, "CSV", _SPLITS),
    *(Case(SetupType.BOUNDING_BOX_3D, f) for f in ("KITTI_3D", "NUSCENES", "CSV")),
    *(Case(SetupType.SCENE_3D, f) for f in ("KITTI_3D", "NUSCENES")),
    *(Case(SetupType.SEMANTIC_SEGMENTATION, f) for f in ("MASK", "COCO")),
    *(Case(SetupType.VIDEO_DETECTION, f) for f in ("COCO_VIDEO", "MOT")),
    Case(SetupType.VIDEO_DETECTION, "COCO_VIDEO", (("extract_frames", True),)),
    *(Case(SetupType.VIDEO_SEGMENTATION, f) for f in ("COCO_VIDEO", "COCO_SEG_VIDEO", "MASK_SEQUENCE")),
    Case(SetupType.VIDEO_SEGMENTATION, "MASK_SEQUENCE", (("semantic", True),)),
    Case(SetupType.VIDEO_SEGMENTATION, "MASK_VIDEO"),
]


def _image(path: Path, seed: int) -> None:
    rng = np.random.default_rng(seed)
    Image.fromarray(rng.integers(0, 255, (HEIGHT, WIDTH, 3), dtype=np.uint8)).save(path)


def _mask(rows: slice, cols: slice) -> Mask:
    """A rectangle of pixels, as the column-major RLE a semantic project stores."""
    pixels = np.zeros((HEIGHT, WIDTH), dtype=np.uint8)
    pixels[rows, cols] = 1
    flat = pixels.flatten(order="F")
    counts, current, run = [], 0, 0
    for value in flat:
        if value != current:
            counts.append(run)
            current, run = int(value), 0
        run += 1
    counts.append(run)
    return Mask(HEIGHT, WIDTH, tuple(counts))


def _objects(preset: SetupType) -> list[Annotation]:
    """The same scene in every geometry: two classes, one object each, one off-centre."""
    if preset in (SetupType.BOUNDING_BOX, SetupType.VIDEO_DETECTION):
        return [
            Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(4.5, 6.25, 20, 14)),
            Annotation(label="bus", kind=AnnotationKind.RECT, box=BBox(30, 10, 25.5, 30)),
        ]
    if preset is SetupType.ORIENTED_BOUNDING_BOX:
        return [
            Annotation(label="car", kind=AnnotationKind.OBBOX, box=BBox(10, 8, 20, 10), rotation=30.0),
            Annotation(label="bus", kind=AnnotationKind.OBBOX, box=BBox(30, 20, 16, 12), rotation=-12.5),
        ]
    if preset in (SetupType.SEGMENTATION, SetupType.VIDEO_SEGMENTATION):
        return [
            Annotation(
                label="car",
                kind=AnnotationKind.POLYGON,
                polygon=Polygon.from_flat([4, 4, 30, 6, 28, 30, 6, 26]),
            ),
            Annotation(
                label="bus", kind=AnnotationKind.POLYGON, polygon=Polygon.from_flat([34, 10, 60, 12, 46, 44])
            ),
        ]
    if preset is SetupType.CLASSIFICATION:
        return [Annotation(label="bus", kind=AnnotationKind.CLASSIFICATION)]
    if preset is SetupType.SEMANTIC_SEGMENTATION:
        return [
            Annotation(label="car", kind=AnnotationKind.MASK, mask=_mask(slice(4, 20), slice(2, 30))),
            Annotation(label="bus", kind=AnnotationKind.MASK, mask=_mask(slice(10, 40), slice(20, 60))),
        ]
    # 3D, lifted from a photograph or drawn in a scene.
    return [
        Annotation(
            label="car",
            kind=AnnotationKind.BOX3D,
            box=BBox(4, 6, 20, 14),
            box3d=Box3D(0.5, 1.2, 8.0, 4.2, 1.8, 1.5, yaw=0.3, pitch=0.05, roll=-0.02),
        ),
        Annotation(
            label="bus",
            kind=AnnotationKind.BOX3D,
            box=BBox(30, 10, 25, 30),
            box3d=Box3D(-2.0, 1.0, 14.0, 11.0, 2.5, 3.2, yaw=-1.1),
        ),
    ]


def _media(repo: ProjectRepository, preset: SetupType) -> list[int]:
    """Add the preset's items and return the image ids to annotate, in order."""
    if preset.is_video:
        import cv2

        repo.videos_dir.mkdir(parents=True, exist_ok=True)
        path = repo.videos_dir / "clip.mp4"
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (WIDTH, HEIGHT))
        rng = np.random.default_rng(7)
        for _ in range(10):
            writer.write(rng.integers(0, 255, (HEIGHT, WIDTH, 3), dtype=np.uint8))
        writer.release()
        video = repo.add_video(VideoRecord(0, str(path.resolve()), "clip.mp4", 1.0, 10.0, 10, WIDTH, HEIGHT))
        repo.register_frames(video, target_fps=5.0)
        return [repo.frame_image_id(video, frame) for frame in (2, 4)]

    repo.images_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    if preset.is_scene:
        from scene_fixtures import ply_bytes, room

        from visiofirm.services import scenes

        for index in range(2):
            points, colours = room(3_000, seed=index)
            path = repo.images_dir / f"room{index}.ply"
            path.write_bytes(ply_bytes(points, colours))
            entries.append((str(path.resolve()), 0, 0))
        repo.add_images(entries)
        for record in repo.images():
            scenes.convert(repo, record.image_id, "+z")
    else:
        for index in range(3):
            path = repo.images_dir / f"im{index}.png"
            _image(path, index)
            entries.append((str(path.resolve()), WIDTH, HEIGHT))
        repo.add_images(entries)
    return [record.image_id for record in repo.images()][:2]


def _seed(root: Path, preset: SetupType) -> ProjectRepository:
    repo = ProjectRepository.create(
        root / f"golden-{uuid.uuid4().hex[:8]}",
        name="Golden",
        setup_type=preset,
        org_id=ensure_organisation(),
    )
    repo.add_classes(["car", "bus", "unused"])
    first, second = _media(repo, preset)
    objects = _objects(preset)
    repo.replace_annotations(first, objects, user_id=1)
    repo.replace_annotations(second, objects[:1], user_id=1)
    # A model's proposal is never exported.
    repo.add_predictions(second, [Annotation(**{**_fields(objects[-1]), "confidence": 0.5})])
    return repo


def _fields(annotation: Annotation) -> dict[str, object]:
    return {name: getattr(annotation, name) for name in ("label", "kind", "box", "polygon", "box3d", "mask")}


@pytest.fixture(scope="module")
def projects(cache_dir: Path) -> Iterator[Callable[[SetupType], ProjectRepository]]:
    made: dict[SetupType, ProjectRepository] = {}

    def get(preset: SetupType) -> ProjectRepository:
        if preset not in made:
            made[preset] = _seed(cache_dir / "golden", preset)
        return made[preset]

    yield get


def _inputs(repo: ProjectRepository) -> dict[str, str]:
    """Hashes of every input file, so a member that copies one is named rather than hashed."""
    files = [f for folder in (repo.images_dir, repo.videos_dir) if folder.is_dir() for f in folder.iterdir()]
    return {hashlib.sha256(f.read_bytes()).hexdigest(): f.name for f in files if f.is_file()}


def _renumbered(name: str, data: bytes, places: dict[int, int]) -> bytes:
    """``data`` with every database image id replaced by the image's place in its project."""
    if name.endswith(".json"):

        def walk(value: object, *, image: bool = False) -> object:
            if isinstance(value, dict):
                return {
                    key: places.get(item, item)
                    if (key == "image_id" or (image and key == "id")) and isinstance(item, int)
                    else walk(item, image=key == "images")
                    for key, item in value.items()
                }
            if isinstance(value, list):
                return [walk(item, image=image) for item in value]
            return value

        return json.dumps(walk(json.loads(data)), sort_keys=True).encode()
    if name.endswith(".csv") and data.startswith(b"image_id,"):
        lines = data.decode().split("\n")
        for index, line in enumerate(lines[1:], start=1):
            first, sep, rest = line.partition(",")
            if first.isdigit():
                lines[index] = f"{places.get(int(first), first)}{sep}{rest}"
        return "\n".join(lines).encode()
    return data


def export_digest(
    repo: ProjectRepository, case: Case, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> dict:
    """Each member of ``case``'s archive: its hash, or what input it copies."""
    import visiofirm.utils.export_utils as image_writers
    import visiofirm.utils.video_export_utils as video_writers

    monkeypatch.setattr(image_writers, "datetime", _FrozenClock)
    monkeypatch.setattr(video_writers, "datetime", _FrozenClock)
    options = dict(case.options)
    if "split_ratios" in options:
        options["split_choices"] = list(options["split_choices"])
        options["split_ratios"] = dict(options["split_ratios"])
    random.seed(1234)
    payload = VFExporter(project=repo, path=str(tmp_path), format=case.format, **options)._generate_export()
    inputs = _inputs(repo)
    places = {record.image_id: place for place, record in enumerate(repo.images(), start=1)}
    members: dict[str, str] = {}
    with zipfile.ZipFile(io.BytesIO(payload.getvalue())) as archive:
        for name in archive.namelist():
            data = archive.read(name)
            digest = hashlib.sha256(data).hexdigest()
            if digest in inputs:
                members[name] = f"copy of {inputs[digest]}"
            elif name.endswith(_ENCODED):
                members[name] = "encoded video"
            elif name.endswith(".png"):
                members[name] = hashlib.sha256(pixels(data)).hexdigest()
            else:
                members[name] = hashlib.sha256(_renumbered(name, data, places)).hexdigest()
    return {"members": members}


def _load() -> dict[str, dict]:
    return json.loads(GOLDEN.read_text(encoding="utf-8")) if GOLDEN.is_file() else {}


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.key)
def test_export_matches_1_6_1(case: Case, projects, monkeypatch, tmp_path) -> None:
    if case.preset.is_scene:
        from visiofirm.services import scenes

        if scenes.missing_modules():
            pytest.skip("the scenes extra is not installed")
    found = export_digest(projects(case.preset), case, monkeypatch, tmp_path)
    if os.environ.get("VF_UPDATE_GOLDEN"):
        golden = _load()
        golden[case.key] = found
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN.write_text(json.dumps(dict(sorted(golden.items())), indent=2) + "\n")
        return
    expected = _load().get(case.key)
    assert expected is not None, f"no golden record for {case.key}: run with VF_UPDATE_GOLDEN=1"
    expected["members"] |= INTENDED.get(case.key, {})
    assert list(found["members"]) == list(expected["members"]), "archive members or their order changed"
    if platform.machine().lower() in ("arm64", "aarch64"):
        # A video frame is decoded and saved as JPEG, both lossy: another processor rounds otherwise.
        frames = [
            name for name in expected["members"] if name.startswith("frames/") and name.endswith(".jpg")
        ]
        found["members"] |= {name: expected["members"][name] for name in frames}
    assert found == expected
