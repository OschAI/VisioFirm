"""Video tracking outside the browser: the Python SDK, the CLI and the agent tools.

Each drives a real server over HTTP, on a clip with a square moving right by
five pixels a frame, so interpolated and tracked boxes can be checked against
where the square really is.
"""

from __future__ import annotations

import hashlib
import io
import time
from pathlib import Path

import httpx
import numpy as np
import pytest
from live_server import serving

cv2 = pytest.importorskip("cv2")

FRAMES = 20


def _clip(path: Path) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 120))
    rng = np.random.default_rng(3)
    background = rng.integers(60, 200, (120, 160, 3), dtype=np.uint8)
    for n in range(FRAMES):
        image = background.copy()
        image[40:70, 10 + 5 * n : 40 + 5 * n] = (40, 40, 220)
        writer.write(image)
    writer.release()


def _x(n: int) -> int:
    return 10 + 5 * n


@pytest.fixture(scope="module")
def server(cache_dir: Path):
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Vid", "User", "viduser", "vid@test.local", "vid-secret", "acme")
    key = generate_api_key(get_user_by_username("viduser").id)
    with serving(visiofirm.create_app()) as url:
        api = httpx.Client(base_url=f"{url}/api/v1", headers={"Authorization": f"Bearer {key}"}, timeout=60)

        path = cache_dir / "interfaces-clip.mp4"
        _clip(path)
        data = path.read_bytes()
        upload = api.post("/uploads").json()["upload_id"]
        api.put(
            f"/uploads/{upload}/chunks",
            files={"chunk": ("clip.mp4", data)},
            data={"file_id": "v", "chunk_index": 0},
        )
        api.post(
            f"/uploads/{upload}/files",
            data={
                "file_id": "v",
                "filename": "clip.mp4",
                "total_chunks": 1,
                "checksum": hashlib.md5(data).hexdigest(),
            },
        )
        created = api.post(
            "/projects",
            json={
                "name": "Moves",
                "setup_type": "Video Detection",
                "classes": ["square"],
                "upload_id": upload,
            },
        )
        assert created.status_code == 201, created.text
        video_id = api.get("/projects/Moves/videos").json()[0]["id"]
        yield {"url": url, "api": api, "key": key, "video_id": video_id, "clip": str(path)}


@pytest.fixture
def project(server):
    """The SDK's handle on the project, with its annotations cleared between tests."""
    from visiofirm import Client

    server["api"].request("DELETE", "/projects/Moves/annotations")
    return Client(server["url"], api_key=server["key"]).project("Moves")


def _box(n: int) -> dict:
    return {"label": "square", "bbox": [_x(n), 40, 30, 30]}


# ------------------------------------------------------------------- the SDK


def test_sdk_tracking_options(server):
    from visiofirm import Client

    options = Client(server["url"], api_key=server["key"]).tracking_options()
    assert "interpolate" in options.methods and "csrt" in options.opencv_trackers


def test_sdk_frames_and_frame_annotations(server, project):
    video_id = server["video_id"]
    frames = project.video_frames(video_id)
    assert [f.frame_number for f in frames] == list(range(FRAMES))
    assert project.save_frame_annotations(video_id, 3, [_box(3)]).saved == 1
    assert project.video_annotations(video_id)[3].annotations[0].bbox == _box(3)["bbox"]


def test_sdk_interpolates_between_keyframes(server, project):
    video_id = server["video_id"]
    for n in (2, 12):
        project.save_frame_annotations(video_id, n, [_box(n)])
    job = project.track(
        video_id,
        start_frame=0,
        end_frame=FRAMES - 1,
        method="interpolate",
        annotations=[{**_box(n), "keyframe_frame": n} for n in (2, 12)],
    )
    assert job.wait(timeout=60).result == {"frames": 9, "stored": 9}
    frames = project.video_annotations(video_id)
    tracked = {int(n): f.predictions for n, f in frames.items() if f.predictions}
    assert sorted(tracked) == list(range(3, 12))
    assert tracked[7][0].bbox[0] == pytest.approx(_x(7)) and tracked[7][0].origin == "tracker:interpolate"


def test_a_draft_save_keeps_a_tracked_box_a_proposal_with_its_origin(server, project):
    """The editor saves a frame as a draft: a tracked box on it must stay a proposal and keep
    saying what made it, or saving would quietly accept every proposal it touched."""
    video_id = server["video_id"]
    proposal = {**_box(5), "confidence": 1.0, "origin": "tracker:csrt"}
    server["api"].request(
        "PUT",
        f"/projects/Moves/videos/{video_id}/frames/5/annotations",
        json={"annotations": [proposal, _box(5)], "draft": True},
    )
    frame = project.video_annotations(video_id)[5]
    assert [p.origin for p in frame.predictions] == ["tracker:csrt"]
    assert len(frame.annotations) == 1


# ------------------------------------------------------------------- the CLI


def test_cli_lists_videos_and_tracks(server, project, tmp_path, monkeypatch, capsys):
    from visiofirm.cli import main

    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(tmp_path / "creds.json"))
    monkeypatch.delenv("VISIOFIRM_TOKEN", raising=False)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert main(["login", server["url"], "--token", server["key"]]) == 0
    video_id = server["video_id"]
    project.save_frame_annotations(video_id, 0, [_box(0)])

    assert main(["videos", "--project", "Moves"]) == 0
    assert "clip.mp4" in capsys.readouterr().out
    command = ["track", str(video_id), "--project", "Moves", "--to", "10", "--tracker", "csrt"]
    assert main(command) == 0
    assert "Tracked 10 frame(s)" in capsys.readouterr().out
    tracked = project.video_annotations(video_id)[10].predictions[0]
    assert abs(tracked.bbox[0] - _x(10)) <= 4 and tracked.origin == "tracker:csrt"
    # Nothing saved in the range: nothing to track from.
    assert main(["track", str(video_id), "--project", "Moves", "--from", "15"]) == 1


# ------------------------------------------------------------- the agent tools


def _tool(server, name: str, **arguments) -> dict:
    payload = server["api"].post(f"/agent/tools/{name}", json={"arguments": arguments}).json()
    assert not payload["isError"], payload
    return payload["structuredContent"]


def test_tools_describe_videos_tracks_and_frames(server, project):
    video_id = server["video_id"]
    for n in (1, 5):
        project.save_frame_annotations(video_id, n, [_box(n)])
    _tool(
        server,
        "track_video",
        project="Moves",
        video_id=video_id,
        start_frame=0,
        end_frame=8,
        method="interpolate",
    )
    deadline = time.time() + 30
    while not _tool(server, "get_video_tracks", project="Moves", video_id=video_id)["tracked"]:
        assert time.time() < deadline, "interpolation never landed"
        time.sleep(0.2)

    videos = _tool(server, "list_videos", project="Moves")["videos"]
    assert (
        videos[0]["video_id"] == video_id and videos[0]["keyframes"] == 2 and videos[0]["tracked_frames"] == 3
    )
    tracks = _tool(server, "get_video_tracks", project="Moves", video_id=video_id)
    assert tracks["keyframes"] == {"square": [1, 5]}
    assert tracks["tracked"] == [{"label": "square", "origin": "tracker:interpolate", "spans": [[2, 4]]}]
    frame = _tool(server, "get_frame_annotations", project="Moves", video_id=video_id, frame=3)
    assert frame["annotations"] == [] and frame["predictions"][0]["bbox"][0] == pytest.approx(_x(3))
    methods = _tool(server, "list_tracking_methods")
    assert "interpolate" in methods["methods"] and "kcf" in methods["opencv_trackers"]


def test_track_video_tool_runs_an_opencv_tracker_as_a_job(server, project):
    video_id = server["video_id"]
    project.save_frame_annotations(video_id, 0, [_box(0)])
    started = _tool(
        server,
        "track_video",
        project="Moves",
        video_id=video_id,
        start_frame=0,
        end_frame=9,
        tracker_type="kcf",
    )
    assert started["keyframes"] == [0]
    done = _tool(server, "wait_job", job_id=started["job_id"], timeout=60)
    assert done["state"] == "completed" and done["result"]["frames"] == 9
    payload = (
        server["api"]
        .post(
            "/agent/tools/track_video",
            json={
                "arguments": {
                    "project": "Moves",
                    "video_id": video_id,
                    "start_frame": 0,
                    "end_frame": 9,
                    "tracker_type": "nope",
                }
            },
        )
        .json()
    )
    assert payload["isError"] and "not in the installed cv2 build" in payload["content"][0]["text"]


def test_set_frame_annotations_asks_first_then_corrects_the_frame(server, project):
    video_id = server["video_id"]
    tool = next(t for t in server["api"].get("/agent/tools").json() if t["name"] == "set_frame_annotations")
    assert tool["destructive"] and tool["scope"] == "write"
    project.save_frame_annotations(video_id, 4, [{"label": "square", "bbox": [0, 0, 10, 10]}])

    dry = _tool(
        server, "set_frame_annotations", project="Moves", video_id=video_id, frame=4, annotations=[_box(4)]
    )
    assert dry["dry_run"] and dry["would_replace"][0]["bbox"] == [0, 0, 10, 10]
    assert project.video_annotations(video_id)[4].annotations[0].bbox == [0, 0, 10, 10]

    done = _tool(
        server,
        "set_frame_annotations",
        project="Moves",
        video_id=video_id,
        frame=4,
        annotations=[_box(4)],
        confirm=True,
    )
    assert done["saved"] == 1
    assert project.video_annotations(video_id)[4].annotations[0].bbox == _box(4)["bbox"]


def test_a_frame_changed_since_it_was_read_is_not_replaced(server, project):
    """By the route, the SDK and the agent's tool alike; a frame without annotations has a tag as well."""
    from visiofirm.errors import PreconditionFailed

    [video] = project.videos()
    path = f"/projects/Moves/videos/{video.id}/frames/6/annotations"
    headers = {"If-Match": video.empty_frame_etag}
    first = server["api"].put(path, json={"annotations": [_box(6)]}, headers=headers)
    assert first.status_code == 200 and first.headers["ETag"] == first.json()["etag"]
    refused = server["api"].put(path, json={"annotations": []}, headers=headers)
    assert refused.status_code == 412 and refused.json()["error"] == "stale"
    assert refused.json()["context"]["current_etag"] == first.json()["etag"]

    tag = project.video_annotations(video.id)[6].etag
    assert tag == first.json()["etag"]
    saved = project.save_frame_annotations(video.id, 6, [_box(6), _box(1)], if_match=tag)
    with pytest.raises(PreconditionFailed):
        project.save_frame_annotations(video.id, 6, [], if_match=tag)

    asked = {"project": "Moves", "video_id": video.id, "frame": 6}
    seen = _tool(server, "get_frame_annotations", **asked)
    assert seen["etag"] == saved.etag
    again = _tool(
        server, "set_frame_annotations", **asked, annotations=[_box(6)], confirm=True, if_match=seen["etag"]
    )
    assert again["etag"] == project.video_annotations(video.id)[6].etag
    stale = {**asked, "annotations": [], "confirm": True, "if_match": seen["etag"]}
    refused = server["api"].post("/agent/tools/set_frame_annotations", json={"arguments": stale})
    assert "changed since you read them" in refused.text


# ---------------------------------------------------- tracks, attributes, keypoints


def test_sdk_tracks_and_attributes(server, project):
    from visiofirm import Box

    video_id = server["video_id"]
    api = server["api"]
    schema = api.put(
        "/projects/Moves/classes/square/schema",
        json={
            "attributes": [
                {
                    "key": "role",
                    "type": "select",
                    "options": ["Passenger", "Driver"],
                    "scope": "track",
                    "default": "Passenger",
                },
                {"key": "activity", "type": "select", "options": ["Sitting", "Walking"], "scope": "frame"},
            ]
        },
    )
    assert schema.status_code == 200, schema.text
    try:
        track = project.create_track(video_id, "square", attributes={"role": "Driver"})
        assert track.label == "square" and track.attributes == {"role": "Driver"}
        assert track.id in {t.id for t in project.tracks(video_id)}
        project.save_frame_annotations(
            video_id,
            0,
            [Box("square", _x(0), 40, 30, 30, track_id=track.id, attributes={"activity": "Sitting"})],
        )
        saved = project.video_annotations(video_id)[0].annotations[0]
        assert saved.track_id == track.id and saved.attributes == {"activity": "Sitting"}
        result = track.set("role", "Passenger")
        assert result.scope == "track" and track.attributes["role"] == "Passenger"
        project.save_frame_annotations(
            video_id,
            5,
            [Box("square", _x(5), 40, 30, 30, track_id=track.id, attributes={"activity": "Sitting"})],
        )
        changed = track.set("activity", "Walking", from_frame=5, until="end")
        assert changed.scope == "frame" and changed.frames == [5]
        frames = project.video_annotations(video_id)
        assert frames[5].annotations[0].attributes == {"activity": "Walking"}
        assert frames[0].annotations[0].attributes == {"activity": "Sitting"}
        updated = project.update_track(track.id, label="square", attributes={"role": "Driver"})
        assert updated.attributes == {"role": "Driver"}
        # Renaming without naming attributes keeps them.
        renamed = project.update_track(track.id, label="square")
        assert renamed.attributes == {"role": "Driver"}
    finally:
        api.put("/projects/Moves/classes/square/schema", json={"attributes": []})
        api.request("DELETE", "/projects/Moves/annotations", params={"video_id": video_id})


def test_sdk_keypoints_tracking_and_tools(server, project, tmp_path, monkeypatch, capsys):
    import io

    from visiofirm import Client

    api = server["api"]
    client = Client(server["url"], api_key=server["key"])
    made = client.create_project(
        "MovesPose", setup_type="Video Keypoints", classes=["person"], files=[server["clip"]]
    )
    assert made.name == "MovesPose"
    pose = client.project("MovesPose")
    schema = pose.class_schema(
        "person",
        attributes=[
            {"key": "activity", "type": "select", "options": ["Sitting", "Walking"], "scope": "frame"}
        ],
        skeleton="coco17",
    )
    assert schema.skeleton is not None
    video_id = pose.videos()[0].id
    points = [[10 + 5 * i, 20 + 5 * i, 2] for i in range(17)]
    moved = [[10 + 5 * i + 5, 20 + 5 * i, 2] for i in range(17)]
    pose.save_frame_annotations(
        video_id, 0, [{"label": "person", "keypoints": points, "attributes": {"activity": "Sitting"}}]
    )
    pose.save_frame_annotations(video_id, 5, [{"label": "person", "keypoints": moved}])
    job = pose.track_keypoints(
        video_id,
        start_frame=0,
        end_frame=5,
        annotations=[
            {
                "label": "person",
                "keypoints": points,
                "keyframe_frame": 0,
                "attributes": {"activity": "Sitting"},
            },
            {"label": "person", "keypoints": moved, "keyframe_frame": 5},
        ],
        method="interpolate",
    )
    result = job.wait(timeout=60)
    assert result.state == "completed", result
    frames = pose.video_annotations(video_id)
    tracked = frames[2].predictions[0]
    assert tracked.origin == "tracker:interpolate" and tracked.track_id is not None
    assert tracked.keypoints[0][0] == pytest.approx(12.0)
    assert tracked.attributes == {"activity": "Sitting"}

    made_track = api.post(
        "/agent/tools/create_track",
        json={"arguments": {"project": "MovesPose", "video_id": video_id, "label": "person"}},
    ).json()
    assert not made_track["isError"], made_track
    extra_id = made_track["structuredContent"]["id"]
    renamed = api.post(
        "/agent/tools/update_track",
        json={"arguments": {"project": "MovesPose", "track_id": extra_id, "label": "person"}},
    ).json()
    assert not renamed["isError"], renamed
    tools = api.post(
        "/agent/tools/list_tracks",
        json={"arguments": {"project": "MovesPose", "video_id": video_id}},
    ).json()
    assert not tools["isError"], tools
    assert extra_id in {t["id"] for t in tools["structuredContent"]["tracks"]}
    track_id = next(t["id"] for t in tools["structuredContent"]["tracks"] if t["id"] != extra_id)
    changed = api.post(
        "/agent/tools/set_track_attribute",
        json={
            "arguments": {
                "project": "MovesPose",
                "track_id": track_id,
                "key": "activity",
                "value": "Walking",
                "from_frame": 2,
                "until": "frame",
            }
        },
    ).json()
    assert not changed["isError"], changed
    assert changed["structuredContent"]["frames"] == [2]

    # CLI: tracks and track-attr
    from visiofirm.cli import main

    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(tmp_path / "creds.json"))
    monkeypatch.delenv("VISIOFIRM_TOKEN", raising=False)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert main(["login", server["url"], "--token", server["key"]]) == 0
    assert main(["tracks", str(video_id), "--project", "MovesPose"]) == 0
    assert "person" in capsys.readouterr().out
    assert (
        main(
            [
                "track-attr",
                str(track_id),
                "activity",
                "Walking",
                "--from",
                "3",
                "--until",
                "frame",
                "--project",
                "MovesPose",
            ]
        )
        == 0
    )
    assert "Track" in capsys.readouterr().out
