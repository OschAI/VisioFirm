"""The video endpoints the front end calls: frames, their annotations, tracking and export."""

from __future__ import annotations

import functional_fixtures
import numpy as np
import pytest
from cached_models import SAM2, needs_model
from functional_fixtures import _finished, _upload

server = functional_fixtures.server
api = functional_fixtures.api
pages = functional_fixtures.pages
project = functional_fixtures.project

pytestmark = pytest.mark.slow


# --------------------------------------------------------------------- video
@pytest.fixture(scope="module")
def video_project(api, cache_dir) -> str:
    import cv2

    path = cache_dir / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 120))
    rng = np.random.default_rng(2)
    for _ in range(20):
        writer.write(rng.integers(0, 255, (120, 160, 3), dtype=np.uint8))
    writer.release()

    upload_id = _upload(api, [("clip.mp4", path.read_bytes())])
    assert (
        api.post(
            "/projects",
            json={
                "name": "Clip",
                "setup_type": "Video Detection",
                "classes": ["car"],
                "upload_id": upload_id,
                "target_fps": 5,
            },
        ).status_code
        == 201
    )
    return "Clip"


def test_video_frames_registered(api, video_project):
    videos = api.get(f"/projects/{video_project}/videos").json()
    assert videos and videos[0]["width"] == 160, "video dimensions must be stored"
    frames = api.get(f"/projects/{video_project}/videos/{videos[0]['id']}/frames").json()
    assert len(frames) > 0


def test_video_frame_annotations_round_trip(api, video_project):
    video_id = api.get(f"/projects/{video_project}/videos").json()[0]["id"]
    assert (
        api.put(
            f"/projects/{video_project}/videos/{video_id}/frames/2/annotations",
            json={"annotations": [{"label": "car", "bbox": [3, 3, 20, 15]}]},
        ).status_code
        == 200
    )
    body = api.get(f"/projects/{video_project}/videos/{video_id}/annotations").json()
    assert body["2"]["annotations"][0]["label"] == "car"


def test_deleting_by_video_stays_inside_the_project(api, project, video_project):
    """video_id was trusted as given, so another project's video lost its annotations."""
    video_id = api.get(f"/projects/{video_project}/videos").json()[0]["id"]
    api.put(
        f"/projects/{video_project}/videos/{video_id}/frames/2/annotations",
        json={"annotations": [{"label": "car", "bbox": [3, 3, 20, 15]}]},
    )
    params = {"video_id": video_id}
    dry = api.request("DELETE", f"/projects/{project}/annotations", params={**params, "dry_run": True}).json()
    assert dry["would_delete"] == 0
    assert api.request("DELETE", f"/projects/{project}/annotations", params=params).json()["deleted"] == 0
    body = api.get(f"/projects/{video_project}/videos/{video_id}/annotations").json()
    assert body["2"]["annotations"][0]["label"] == "car"


@needs_model(SAM2)
def test_sam2_tracking_follows_the_object(api, cache_dir):
    """SAM 2's video model, seeded with one box, follows a square across the frames."""
    import cv2

    path = cache_dir / "square.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 240))
    for frame in range(10):
        image = np.full((240, 320, 3), 30, dtype=np.uint8)
        cv2.rectangle(image, (40 + 15 * frame, 80), (100 + 15 * frame, 140), (240, 240, 240), -1)
        writer.write(image)
    writer.release()
    upload_id = _upload(api, [("square.mp4", path.read_bytes())])
    created = api.post(
        "/projects",
        json={"name": "Square", "setup_type": "Video Detection", "classes": ["box"], "upload_id": upload_id},
    )
    assert created.status_code == 201, created.text
    video_id = api.get("/projects/Square/videos").json()[0]["id"]
    job = api.post(
        f"/projects/Square/videos/{video_id}/tracking",
        json={
            "method": "sam2",
            "start_frame": 0,
            "end_frame": 9,
            "device": "cpu",
            "annotations": [{"label": "box", "bbox": [40, 80, 60, 60]}],
        },
    ).json()
    state = _finished(api, job)
    assert state["state"] == "completed", state
    frames = api.get(f"/projects/Square/videos/{video_id}/annotations").json()
    # Stored at the frames the project samples; the last one is the furthest along.
    frame, tracked = max(((int(n), f["predictions"]) for n, f in frames.items() if f["predictions"]))
    x, _, width, _ = tracked[0]["bbox"]
    assert abs(x - (40 + 15 * frame)) <= 6 and abs(width - 60) <= 8, (frame, tracked[0])


def test_video_export(api, video_project):
    assert (
        api.post(
            f"/projects/{video_project}/exports",
            json={"format": "COCO_VIDEO", "split_choices": ["train"], "split_ratios": {"train": 100}},
        ).status_code
        == 200
    )
