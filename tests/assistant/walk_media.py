"""The walk through the tools of the other kinds of project: videos, 3D, text, one label per image."""

from __future__ import annotations

import time
from pathlib import Path

from tests.assistant.people import Person, new_project, upload
from tests.assistant.shapes import Recorder
from tests.assistant.walk_images import until_done
from tests.scene_fixtures import ply_bytes, room
from tests.test_video_interfaces import _clip

DRUM = [0.8, -1.2]  # x and z of the second of the room's solids, levelled


def videos(do: Recorder, people: dict[str, Person], org: str, folder: Path) -> None:
    owner = people["owner"]
    _clip(folder / "road.mp4")
    held = upload(owner, road_mp4=(folder / "road.mp4").read_bytes())
    name = new_project(owner, org, "WalkVideo", "Video Detection", images=0, upload_id=held)
    video = do(owner, "list_videos", project=name)["videos"][0]["video_id"]
    where = {"project": name, "video_id": video}
    do(owner, "list_tracking_methods")
    do(owner, "view_frame", **where, frame=0)
    do(owner, "detect_frame", **where, frame=0, prompt="car")
    do(owner, "segment_frame", **where, frame=0, points=[[25, 20]])
    for frame, left in ((0, 10), (4, 30)):
        boxes = [{"label": "car", "bbox": [left, 40, 30, 30]}]
        do(owner, "set_frame_annotations", f"frame {frame}", **where, frame=frame, annotations=boxes)
    do(owner, "track_video", **where, start_frame=0, end_frame=4, method="interpolate")
    until_done(owner)
    do(owner, "get_video_tracks", **where)
    do(owner, "get_frame_annotations", **where, frame=2)
    speed = {"key": "speed", "type": "number", "scope": "track"}
    owner.call("set_attributes", project=name, class_name="car", attributes=[speed])
    track = do(owner, "create_track", **where, label="car")["id"]
    do(owner, "update_track", project=name, track_id=track, attributes={"speed": 3})
    do(owner, "set_track_attribute", project=name, track_id=track, key="speed", value=4)
    do(owner, "list_tracks", **where)
    whole = do(owner, "get_frame_annotations", "of a track", **where, frame=4)["annotations"][0]["track_id"]
    rest = do(owner, "split_track", project=name, track_id=whole, at_frame=2)["track"]["id"]
    do(owner, "merge_tracks", project=name, track_id=rest, into=whole)
    do(owner, "delete_track", project=name, track_id=whole)
    do(owner, "query_items", "of videos", project=name, order="name")


def three_d(do: Recorder, people: dict[str, Person], org: str) -> None:
    owner = people["owner"]
    name = new_project(owner, org, "WalkDepth", "3D Bounding Box", images=1)
    first = {"project": name, "image": "i0.png"}
    do(owner, "estimate_depth", **first, preview=True)
    do(owner, "estimate_depth", "of all", project=name, all_images=True)
    until_done(owner)
    do(owner, "lift_box3d", **first, bbox=[10, 10, 30, 30], save_as_prediction="car")

    held = upload(owner, room_ply=ply_bytes(*room(160_000)))
    name = new_project(owner, org, "WalkScene", "3D Scene", images=0, classes=["crate"], upload_id=held)
    scene = {"project": name, "image": "room.ply"}
    deadline = time.time() + 30  # the import converts it first, and one job at a time may
    while not owner.client.get(f"/projects/{name}/scenes/room.ply").json()["ready"]:
        assert time.time() < deadline
        time.sleep(0.05)
    do(owner, "convert_scene", **scene)
    until_done(owner)
    do(owner, "scene_box", **scene, point=DRUM, save_as_prediction="crate")
    box = owner.call("scene_box", **scene, point=DRUM)["box3d"]
    do(owner, "fit_scene_box", **scene, box3d=box)
    do(owner, "view_scene", **scene, max_side=200)
    do(owner, "set_scene_up", **scene, up="flip")


def text_and_labels(do: Recorder, people: dict[str, Person], org: str) -> None:
    owner = people["owner"]
    name = new_project(owner, org, "WalkText", "Text Recognition (OCR)", images=1, classes=["text"])
    first = {"project": name, "image": "i0.png"}
    do(owner, "read_text", **first)
    do(owner, "ocr_region", **first, region={"bbox": [1, 1, 30, 30]})
    line = {"label": "text", "bbox": [4, 4, 20, 9], "text": "HARBOUR"}
    owner.call("save_annotations", project=name, annotations={"i0.png": [line]}, confirm=True)
    found = do(owner, "search_text", project=name, q="harb")
    assert found
    ids = [a["id"] for a in owner.call("get_annotations", **first)["annotations"]]
    do(owner, "set_reading_order", **first, annotation_ids=ids)
    name = new_project(owner, org, "WalkLabels", "Classification")
    do(owner, "classify_images", project=name, labels={"i0.png": "car"})
