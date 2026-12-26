"""A small clip, its project and the boxes and keypoints tracked in it."""

from __future__ import annotations

import uuid
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest
from conftest import ensure_organisation

from visiofirm.annotypes.keypoints import box_of_joints
from visiofirm.core.fields import parse_attribute_schema
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.inference.tracking.kinds import pose

WIDTH, HEIGHT, FRAMES = 160, 120, 20


ATTRS = [
    {
        "key": "role",
        "type": "select",
        "options": ["Passenger", "Driver"],
        "scope": "track",
        "default": "Passenger",
    },
    {"key": "activity", "type": "select", "options": ["Sitting", "Standing", "Walking"], "scope": "frame"},
    {"key": "occluded", "type": "bool", "scope": "frame"},
]


def _kp_annotation(label: str, points, **of_track) -> Annotation:
    joints = [(float(x), float(y), int(seen)) for x, y, seen in points]
    return replace(pose(label, joints, box_of_joints(joints)), **of_track)


def _write_clip(path: Path, *, pattern: bool = True) -> None:
    rng = np.random.default_rng(11)
    background = cv2.GaussianBlur(rng.integers(60, 190, (HEIGHT, WIDTH, 3), dtype=np.uint8), (5, 5), 0)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (WIDTH, HEIGHT))
    patch = rng.integers(0, 255, (34, 34, 3), dtype=np.uint8) if pattern else None
    for n in range(FRAMES):
        image = background.copy()
        x = 12 + 4 * n
        if patch is not None:
            image[40:74, x : x + 34] = patch
        else:
            cv2.rectangle(image, (x, 40), (x + 34, 74), (30, 40, 220), -1)
        writer.write(image)
    writer.release()


def _repo(cache_dir: Path, *, setup: SetupType = SetupType.VIDEO_DETECTION) -> ProjectRepository:
    repo = ProjectRepository.create(
        cache_dir / f"tracks-{uuid.uuid4().hex[:8]}",
        name="Tracks",
        setup_type=setup,
        org_id=ensure_organisation(),
    )
    repo.classes.add(["car", "truck"])
    repo.classes.set_schema("car", attributes=parse_attribute_schema(ATTRS, media="video"), skeleton=None)
    repo.videos_dir.mkdir(parents=True, exist_ok=True)
    path = repo.videos_dir / "clip.mp4"
    _write_clip(path)
    video_id = repo.videos.add(
        VideoRecord(0, str(path.resolve()), "clip.mp4", FRAMES / 10, 10.0, FRAMES, WIDTH, HEIGHT)
    )
    repo.videos.register_frames(video_id, target_fps=10.0)
    return repo


@pytest.fixture(scope="module")
def project_cache(cache_dir: Path) -> ProjectRepository:
    return _repo(cache_dir)


def _box(
    n: int, *, label: str = "car", track_id: int | None = None, attributes: str | None = None
) -> Annotation:
    return Annotation(
        label=label,
        kind=AnnotationKind.RECT,
        box=BBox(40 + 5 * n, 40, 30, 30),
        track_id=track_id,
        attributes=attributes,
    )
