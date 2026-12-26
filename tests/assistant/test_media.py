"""Videos, depth and scenes, and every option a model is told."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest

from tests.assistant.people import new_project
from tests.test_video_interfaces import _clip

pytestmark = pytest.mark.slow

BOX = {"label": "car", "bbox": [4, 4, 20, 20]}


def test_a_depth_batch_runs_as_a_job_its_owner_alone_can_follow(people, org, monkeypatch) -> None:
    estimated = []
    monkeypatch.setattr(
        "visiofirm.services.depth.maps.estimate_for_image",
        lambda repo, path, **how: estimated.append((Path(path).name, how["model"])),
    )
    owner, editor, viewer = people["owner"], people["editor"], people["viewer"]
    name = new_project(owner, org, "IfDepth", "3D Bounding Box")
    editor.refused("estimate_depth", project=name)
    editor.refused("estimate_depth", project=name, image="i0.png", all_images=True)
    viewer.refused("estimate_depth", project=name, all_images=True)
    missing = editor.refused("estimate_depth", project=name, image="missing.png")
    assert (
        missing == 'Image not found in project {"project": "IfDepth", "image": "missing.png"}'
    )  # no folders
    job = editor.call("estimate_depth", project=name, all_images=True, model="moge-2-vits")["job_id"]
    assert "not found" in owner.refused("wait_job", job_id=job)
    assert "not found" in owner.refused("cancel_job", job_id=job)
    done = editor.call("wait_job", job_id=job, timeout=20)
    assert (done["state"], *done["result"].values()) == ("completed", 2, 0, [], {})
    assert sorted(estimated) == [("i0.png", "moge-2-vits"), ("i1.png", "moge-2-vits")]


def test_a_scene_is_converted_again_and_levelled(people, org) -> None:
    from scene_fixtures import ply_bytes, room

    from visiofirm.services.scenes import support

    if support.missing_modules():
        pytest.skip("the scenes extra is not installed")
    owner, viewer = people["owner"], people["viewer"]
    points, colours = room(4000)
    upload = owner.client.post("/uploads").json()["upload_id"]
    scan = ("files", ("room.ply", ply_bytes(points, colours), "application/octet-stream"))
    owner.client.post(f"/uploads/{upload}/batch", files=[scan])
    made = owner.call(
        "create_project", name="IfScene", setup_type="3D Scene", classes=["crate"], org=org, upload_id=upload
    )
    name = made["name"]
    where = {"project": name, "image": "room.ply"}
    viewer.refused("convert_scene", **where)
    deadline = time.time() + 30  # the import converts it first, and one job at a time may
    while not owner.client.get(f"/projects/{name}/scenes/room.ply").json()["ready"]:
        assert time.time() < deadline
        time.sleep(0.05)
    job = owner.call("convert_scene", **where, up_axis="+z")["job_id"]
    assert owner.call("wait_job", job_id=job, timeout=60)["state"] == "completed"
    viewer.refused("set_scene_up", **where, up="flip")
    assert owner.call("set_scene_up", **where, up="+y")["up_axis"] == "+y"


def test_a_video_is_saved_tracked_and_cleared_by_frame(people, org, tmp_path) -> None:
    owner, editor, viewer = people["owner"], people["editor"], people["viewer"]
    _clip(tmp_path / "road.mp4")
    upload = owner.client.post("/uploads").json()["upload_id"]
    clip = ("files", ("road.mp4", (tmp_path / "road.mp4").read_bytes(), "video/mp4"))
    owner.client.post(f"/uploads/{upload}/batch", files=[clip])
    made = owner.call(
        "create_project",
        name="IfVideo",
        setup_type="Video Detection",
        classes=["car", "bus"],
        org=org,
        upload_id=upload,
    )
    name = made["name"]
    video = owner.call("list_videos", project=name)["videos"][0]["video_id"]
    where = {"project": name, "video_id": video}
    first = {**where, "frame": 0, "annotations": [{"label": "car", "bbox": [10, 40, 30, 30]}]}
    viewer.refused("set_frame_annotations", **first, confirm=True)

    def frame(number: int) -> dict:
        return editor.call("get_frame_annotations", **where, frame=number)

    preview = editor.call("set_frame_annotations", **first)
    assert preview["dry_run"] and frame(0)["annotations"] == []
    editor.call("set_frame_annotations", **first, confirm=True)
    last = {**where, "frame": 4, "annotations": [{"label": "car", "bbox": [30, 40, 30, 30]}]}
    editor.call("set_frame_annotations", **last, confirm=True)
    for number in (-1, 10_000):
        for confirm in (False, True):
            editor.refused("set_frame_annotations", **{**first, "frame": number}, confirm=confirm)

    tracking = {**where, "start_frame": 0, "end_frame": 4, "method": "interpolate"}
    job = editor.call("track_video", **tracking, bbox_padding_px=5, output_type="bbox")["job_id"]
    assert editor.call("wait_job", job_id=job, timeout=60)["state"] == "completed"
    followed = frame(2)["predictions"][0]
    assert followed["bbox"] == pytest.approx([15, 35, 40, 40], abs=0.6)
    (span,) = editor.call("get_video_tracks", **where)["tracked"]
    assert span["label"] == "car" and span["origin"] == "tracker:interpolate"

    tracked = {key: followed[key] for key in ("label", "bbox", "confidence", "track_id") if key in followed}
    # A draft keeps the predictions it is given as such; a save settles them.
    work = {**where, "frame": 2, "annotations": [{"label": "car", "bbox": [1, 1, 9, 9]}, tracked]}
    kept = editor.call("set_frame_annotations", **work, draft=True, confirm=True)
    assert kept["saved"] == 2 and len(frame(2)["predictions"]) == 1
    editor.call("set_frame_annotations", **work, confirm=True)
    assert frame(2)["predictions"] == []

    span = {**where, "start_frame": 1, "end_frame": 3}
    counted = editor.call("delete_annotations", **span)
    assert counted["would_delete"] == 4 and len(frame(1)["predictions"]) == 1
    assert editor.call("delete_annotations", **span, confirm=True)["deleted"] == 4
    assert [len(frame(n)["annotations"]) for n in (0, 2, 4)] == [1, 0, 1]
    assert editor.call("delete_annotations", **span, confirm=True)["deleted"] == 0


def test_the_models_are_told_every_option(people, org, monkeypatch) -> None:
    from visiofirm.domain import Annotation, AnnotationKind, BBox, Box3D
    from visiofirm.services import click_segment, detect
    from visiofirm.services.depth import lifting
    from visiofirm.services.preannotate import running

    told: dict[str, dict] = {}

    def answering(key: str, answer):
        def stub(*args, **how):
            told[key] = {**how, "args": args}
            return answer

        return stub

    box = Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(1, 1, 9, 9), confidence=0.8)
    mask = np.zeros((60, 60), dtype=bool)
    mask[10:30, 20:50] = True
    clicked = click_segment.ClickResult(mask=mask, score=0.9, backend="stub")
    lifted = Box3D(cx=0.1, cy=0.2, cz=3.0, length=1.0, width=0.8, height=0.5, yaw=0.3)
    monkeypatch.setattr(detect, "detect", answering("detect", [box]))
    monkeypatch.setattr(running, "run_preannotation", answering("run", {"processed": 0}))
    monkeypatch.setattr(click_segment.SEGMENTER, "click", answering("click", clicked))
    for lift in ("lift_object", "lift_mask", "lift_rect"):
        monkeypatch.setattr(lifting, lift, answering(lift, lifted))
    owner = people["owner"]
    name = new_project(owner, org, "IfModels", "3D Bounding Box")
    where = {"project": name, "image": "i0.png"}

    owner.call("detect", **where, mode="custom-model", model="mine.pt", device="cpu", box_threshold=0.4)
    asked = told["detect"]["args"][3]
    assert (asked.mode, asked.model) == ("custom-model", "mine.pt")
    assert (asked.device, asked.box_threshold) == ("cpu", 0.4)
    owner.refused("detect", **where, device="toaster")
    job = owner.call("run_preannotation", project=name, device="cpu", segmenter="sam2.1-base")["job_id"]
    assert owner.call("wait_job", job_id=job, timeout=20)["state"] == "completed"
    request = told["run"]["args"][1]
    assert (request.device, request.segmenter, request.box_threshold) == ("cpu", "sam2.1-base", 0.2)

    point = {"points": [[25, 20]]}
    found = owner.call(
        "segment", **where, **point, mask=True, box3d=True, model="moge-2-vits", whole_object=False
    )
    assert told["click"]["whole_object"] is False and told["lift_object"]["model"] == "moge-2-vits"
    assert found["box3d"]["cz"] == 3.0 and found["mask"]["size"] == [60, 60]
    assert sum(found["mask"]["counts"][1::2]) == 600 and found["bbox"][:2] == [20, 10]
    owner.call("segment", **where, **point)
    assert told["click"]["whole_object"] is True
    assert "one label per point" in owner.refused("segment", **where, **point, labels=[1, 0])

    outline = [[10, 10], [40, 10], [40, 40]]
    rectangle = {**where, "bbox": [10, 10, 30, 30]}
    owner.call("lift_box3d", **rectangle, polygon=outline, model="moge-2-vits", device="cpu")
    assert told["lift_mask"]["args"][2] == [(10.0, 10.0), (40.0, 10.0), (40.0, 40.0)]
    assert told["lift_mask"]["device"] == "cpu" and told["lift_mask"]["model"] == "moge-2-vits"
    owner.call("lift_box3d", **rectangle, fit_to_object=False, device="cpu")
    assert told["lift_rect"]["device"] == "cpu"
    kept = owner.call("lift_box3d", **rectangle, polygon=outline, save_as_prediction="car", confidence=0.5)
    assert kept["saved_as_prediction"] == 1
    stored = owner.call("get_annotations", **where)["predictions"][0]
    assert stored["box3d"]["yaw"] == 0.3 and stored["confidence"] == 0.5


def test_a_depth_map_is_shown_and_its_camera_follows_the_lens(people, org, monkeypatch) -> None:
    from visiofirm.inference import depth

    asked = []

    def estimate(image, *, model, device=None):
        asked.append((model, device))
        return depth.DepthMap(np.linspace(1, 9, 3600, dtype=np.float32).reshape(60, 60), model)

    owner, viewer = people["owner"], people["viewer"]
    name = new_project(owner, org, "IfLens", "3D Bounding Box", images=1)
    monkeypatch.setattr(depth, "estimate", estimate)
    where = {"project": name, "image": "i0.png"}
    out = owner.answer("estimate_depth", **where, device="cpu", hfov=90, preview=True, model="moge-2-vits")
    assert not out["isError"], out["content"]
    assert asked == [("moge-2-vits", "cpu")]
    camera = out["structuredContent"]["camera"]
    assert camera["fx"] == pytest.approx(30) and camera["cx"] == pytest.approx(30, abs=1)
    picture = next(part for part in out["content"] if part["type"] == "image")
    assert picture["mimeType"] == "image/png"
    wide = viewer.call("estimate_depth", **where, hfov=120)["camera"]
    assert wide["fx"] < camera["fx"] and len(asked) == 1  # the same map, from the cache
