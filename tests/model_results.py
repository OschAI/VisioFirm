"""What the models, the interpolation and the 3D fitting answer on fixed pictures and a made-up room; a clip to track in.

Each case gives plain numbers, which ``test_model_results.py`` compares with those kept in ``golden/model_results.json``.
"""

from __future__ import annotations

import json
import shutil
import uuid
from collections.abc import Callable, Mapping, Sequence
from functools import cache
from pathlib import Path

import cv2
import numpy as np
from cached_models import SAM2, is_cached, moge_cached
from conftest import ensure_organisation
from PIL import Image, ImageDraw, ImageFont
from scene_fixtures import SOLIDS, camera_scan, room

from visiofirm.annotypes.coordinates import points_of
from visiofirm.config import WEIGHTS_FOLDER
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, Box3D, SetupType, VideoRecord
from visiofirm.inference.ocr.reading import read_text
from visiofirm.inference.ocr.tesseract import TesseractEngine
from visiofirm.inference.registry import ultralytics_installed
from visiofirm.inference.tracking.methods import TrackSettings
from visiofirm.schemas.predictions import PreannotateRequest
from visiofirm.services.click_segment import ClickSegmenter
from visiofirm.services.depth import clouds, lifting, maps
from visiofirm.services.jobs import Job, JobHandle
from visiofirm.services.preannotate.running import run_preannotation
from visiofirm.services.scenes import fitting, levelling, support
from visiofirm.services.tracking.running import run_tracking

PICTURES = Path(__file__).parent / "pictures"  # whose they are: CREDITS.md there
WIDTH, HEIGHT, FRAMES, SIDE = 320, 240, 24, 48


SAM = is_cached(SAM2)
DINO = is_cached("IDEA-Research/grounding-dino-tiny")
MOGE = moge_cached("moge-2-vitl")
TESSERACT = shutil.which("tesseract") is not None
YOLO = ultralytics_installed() and (Path(WEIGHTS_FOLDER) / "yolo26n.pt").is_file()


def numbers(annotation: Annotation) -> dict[str, object]:
    """An annotation as what is worth comparing: an outline by its bounds and area, a mask by its pixels."""
    found: dict[str, object] = {"label": annotation.label, "kind": annotation.kind.value}
    if annotation.confidence is not None:
        found["score"] = round(annotation.confidence, 4)
    if annotation.box3d is not None:
        found["box3d"] = [round(v, 3) for v in annotation.box3d.as_values().values()]
    if annotation.polygon is not None:
        outline = np.array(annotation.polygon.points, np.float32).reshape(-1, 2)
        found["area"] = round(float(cv2.contourArea(outline)))
    if annotation.mask is not None:
        found["area"] = annotation.mask.area
    if annotation.kind is AnnotationKind.KEYPOINTS:
        found["points"] = [[round(float(v), 2) for v in point] for point in points_of(annotation)]
    if (bounds := annotation.bounds) is not None:
        found["bounds"] = [round(v, 2) for v in bounds.xywh]
    return found


def _handle() -> JobHandle:
    return JobHandle(Job("golden", "test", "golden"))


def _project(folder: Path, kind: SetupType, classes: Sequence[str]) -> ProjectRepository:
    name = f"Golden-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        folder / "golden" / name, name=name, setup_type=kind, org_id=ensure_organisation()
    )
    repo.classes.add(list(classes))
    return repo


def _add(repo: ProjectRepository, path: Path) -> int:
    with Image.open(path) as picture:
        repo.images.add([(str(path), picture.width, picture.height)])
    return repo.images.at(str(path)).image_id


# ------------------------------------------------------------------ pictures
def preannotated(
    folder: Path, kind: SetupType, classes: Sequence[str], pictures: Sequence[str], **request: object
) -> object:
    repo = _project(folder, kind, classes)
    ids = {name: _add(repo, PICTURES / name) for name in pictures}
    run_preannotation(repo, PreannotateRequest(**{"device": "cpu", **request}), _handle())
    return {
        name: sorted((numbers(a) for a in repo.annotations.of_image(one)), key=lambda a: -a["score"])
        for name, one in ids.items()
    }


def clicked(points: list[tuple[float, float]], box: tuple[float, ...] | None = None, **how: bool) -> object:
    from visiofirm.inference.segmentation import load_segmenter

    segmenter = ClickSegmenter(loader=lambda: load_segmenter("sam2", device="cpu"))
    try:
        labels = [1] * len(points)
        found = segmenter.click(str(PICTURES / "zebra.jpg"), "golden", points, labels, box, **how)
    finally:
        segmenter.shutdown()
    x, y, width, height = cv2.boundingRect(found.mask.astype(np.uint8))
    return {
        "score": round(found.score, 4),
        "area": int(found.mask.sum()),
        "bounds": [x, y, width, height],
    }


def page() -> Image.Image:
    picture = Image.new("RGB", (640, 300), "white")
    draw = ImageDraw.Draw(picture)
    font = ImageFont.load_default(28)
    draw.text((40, 30), "Annotate every picture", fill="black", font=font)
    draw.text((40, 70), "with 25 classes", fill="black", font=font)
    draw.text((40, 200), "Second paragraph here", fill="black", font=font)
    return picture


def read(granularity: str, region: tuple[float, float, float, float] | None = None) -> object:
    found = read_text(TesseractEngine(), page(), region=region, languages=["en"], granularity=granularity)
    return [
        {"text": box.text, "score": round(box.confidence, 4), "bounds": [round(v, 2) for v in box.box]}
        for box in found
    ]


# --------------------------------------------------------------- 3D
def measured(folder: Path, name: str, rect: tuple[float, float, float, float]) -> object:
    """A picture's depth on a coarse grid, its camera, and the boxes lifted from it."""
    repo = _project(folder, SetupType.BOUNDING_BOX_3D, ["thing"])
    path = PICTURES / name
    _add(repo, path)
    found, record = maps.estimate_for_image(repo, str(path), device="cpu")
    grid = np.where(found.valid, found.data, 0.0).astype(np.float64)[30::120, 30::120]
    x, y, w, h = rect
    corners = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    cloud = clouds.cloud_for_image(repo, str(path), stride=8)
    return {
        "grid": np.round(grid, 3).tolist(),
        "camera": [round(v, 2) for v in (record.fx, record.fy, record.cx, record.cy)],
        "range": [round(record.min_depth, 3), round(record.max_depth, 2)],
        "rect": _box(lifting.lift_rect(repo, str(path), BBox(*rect))),
        "outline": _box(lifting.lift_mask(repo, str(path), corners)),
        "points": len(cloud),
        "turn": np.round(cloud.rotation, 3).ravel().tolist(),
    }


def _box(box: Box3D) -> list[float]:
    return [round(v, 3) for v in box.as_values().values()]


def fitted() -> object:
    """Clicks on the made-up room's two solids, a drawn box fitted to one, and up as each scan has it."""
    points, _ = room()
    turn = np.asarray(levelling.ROTATIONS["+z"])
    level = points.astype(np.float64) @ turn.T
    tops = [turn @ np.array([*solid.centre, solid.size[2]]) for solid in SOLIDS]
    boxes = [fitting.click_box(level, top) for top in tops]
    loose = Box3D(boxes[0].cx, boxes[0].cy, boxes[0].cz, 0.75, 0.55, 0.6, yaw=boxes[0].yaw)
    ups = [levelling.estimated_up(cloud.astype(np.float64)) for cloud in (points, camera_scan(points))]
    return {
        "clicked": [_box(box) for box in boxes],
        "fitted": _box(fitting.fit_to_points(level, loose)),
        "up": [np.round(up, 4).tolist() for up in ups],
    }


# ------------------------------------------------------------- video
def place(n: int) -> BBox:
    return BBox(30 + 8 * n, 80 + round(30 * np.sin(n / FRAMES * np.pi)), SIDE, SIDE)


@cache
def _clip(folder: Path) -> Path:
    rng = np.random.default_rng(7)
    background = cv2.GaussianBlur(rng.integers(60, 200, (HEIGHT, WIDTH, 3), dtype=np.uint8), (5, 5), 0)
    patch = np.zeros((SIDE, SIDE, 3), np.uint8)
    patch[:] = (40, 40, 220)
    patch[8:24, 8:24] = (240, 240, 40)
    patch[24:40, 24:40] = (30, 200, 30)
    path = folder / f"golden-{uuid.uuid4().hex[:8]}.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 25.0, (WIDTH, HEIGHT))
    for n in range(FRAMES):
        image, box = background.copy(), place(n)
        image[int(box.y) : int(box.y) + SIDE, int(box.x) : int(box.x) + SIDE] = patch
        writer.write(image)
    writer.release()
    return path


def _drawn(n: int, keypoints: bool) -> Annotation:
    box = place(n)
    if not keypoints:
        return Annotation("square", AnnotationKind.RECT, box)
    corners = [
        [box.x + dx, box.y + dy, seen] for dx, dy, seen in ((8, 8, 2), (24, 24, 1), (40, 40, 2), (0, 0, 0))
    ]
    return Annotation("square", AnnotationKind.KEYPOINTS, box, geometry=json.dumps({"points": corners}))


def tracked(
    folder: Path, keys: Sequence[int], *, keypoints: bool = False, **how: object
) -> dict[str, list[dict[str, object]]]:
    kind = SetupType.VIDEO_DETECTION
    repo = _project(folder, kind, ["square"])
    path = _clip(folder)
    video_id = repo.videos.add(VideoRecord(0, str(path), path.name, FRAMES / 25, 25.0, FRAMES, WIDTH, HEIGHT))
    repo.videos.register_frames(video_id, target_fps=25.0)
    settings = TrackSettings(kind="keypoints" if keypoints else "shape", device="cpu", **how)
    keyframes = {n: [_drawn(n, keypoints)] for n in keys}
    run_tracking(repo, repo.videos.get(video_id), keyframes, FRAMES - 1, settings, _handle())
    found = repo.videos.annotations(video_id)
    return {str(n): [numbers(a) for a in group] for n, group in sorted(found.items()) if group}


Case = Callable[[Path], object]
PHOTOGRAPHS = ("street.jpg", "zebra.jpg", "elephants.jpg")
CLASSES = ("car", "bus", "zebra", "elephant")

CASES: Mapping[str, tuple[bool, Case]] = {
    "detect/grounding-dino": (DINO, lambda f: preannotated(f, SetupType.BOUNDING_BOX, CLASSES, PHOTOGRAPHS)),
    "detect/rt-detr": (
        is_cached("PekingU/rtdetr_v2_r18vd"),
        lambda f: preannotated(
            f, SetupType.BOUNDING_BOX, CLASSES, PHOTOGRAPHS, mode="custom-model", model="rtdetr-v2-r18"
        ),
    ),
    "detect/yolo": (
        YOLO,
        lambda f: preannotated(
            f, SetupType.BOUNDING_BOX, CLASSES, PHOTOGRAPHS, mode="custom-model", model="yolo26n.pt"
        ),
    ),
    "segment/outlines": (
        DINO and SAM,
        lambda f: preannotated(f, SetupType.SEGMENTATION, CLASSES, PHOTOGRAPHS[1:], segmenter="sam2"),
    ),
    "segment/yolo-boxes": (
        YOLO and SAM,
        lambda f: preannotated(
            f, SetupType.SEGMENTATION, CLASSES, PHOTOGRAPHS[1:], mode="custom-model", model="yolo26n.pt"
        ),
    ),
    "segment/label-map": (
        DINO and SAM,
        lambda f: preannotated(
            f, SetupType.SEMANTIC_SEGMENTATION, CLASSES, PHOTOGRAPHS[2:], segmenter="sam2"
        ),
    ),
    "classify/clip": (
        is_cached("openai/clip-vit-base-patch32"),
        lambda f: preannotated(f, SetupType.CLASSIFICATION, CLASSES, PHOTOGRAPHS, mode="clip"),
    ),
    "click/point": (SAM, lambda _: clicked([(490.0, 180.0)])),
    "click/whole": (SAM, lambda _: clicked([(490.0, 180.0)], whole_object=True)),
    "click/box": (SAM, lambda _: clicked([], (345.0, 35.0, 600.0, 400.0))),
    "read/word": (TESSERACT, lambda _: read("word")),
    "read/line": (TESSERACT, lambda _: read("line")),
    "read/block": (TESSERACT, lambda _: read("block")),
    "read/region": (TESSERACT, lambda _: read("line", (30.0, 60.0, 400.0, 50.0))),
    "depth/street": (MOGE, lambda f: measured(f, "street.jpg", (326.0, 262.0, 90.0, 66.0))),
    "depth/boxes": (
        MOGE and DINO and SAM,
        lambda f: preannotated(f, SetupType.BOUNDING_BOX_3D, CLASSES, PHOTOGRAPHS[2:], segmenter="sam2"),
    ),
    "scene/room": (not support.missing_modules(), lambda _: fitted()),
    "track/interpolate": (True, lambda f: tracked(f, (2, 9, 20), method="interpolate")),
    "track/interpolate-joints": (
        True,
        lambda f: tracked(f, (2, 9, 20), keypoints=True, method="interpolate"),
    ),
}
