"""Video tracking outside the browser: the Python SDK, the CLI and the agent tools.

Each drives a real server over HTTP, on a clip with a square moving right by
five pixels a frame, so interpolated and tracked boxes can be checked against
where the square really is.
"""

from __future__ import annotations

import hashlib
import io
import socket
import threading
import time
from pathlib import Path

import httpx
import numpy as np
import pytest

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
    import uvicorn

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Vid", "User", "viduser", "vid@test.local", "vid-secret", "acme")
    key = generate_api_key(get_user_by_username("viduser").id)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(
        uvicorn.Config(visiofirm.create_app(), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{url}/api/v1/health").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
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
        json={"name": "Moves", "setup_type": "Video Detection", "classes": ["square"], "upload_id": upload},
    )
    assert created.status_code == 201, created.text
    video_id = api.get("/projects/Moves/videos").json()[0]["id"]
    yield {"url": url, "api": api, "key": key, "video_id": video_id}
    srv.should_exit = True
    thread.join(timeout=10)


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
    assert "interpolate" in options["methods"] and "csrt" in options["opencv_trackers"]


def test_sdk_frames_and_frame_annotations(server, project):
    video_id = server["video_id"]
    frames = project.video_frames(video_id)
    assert [f["frame_number"] for f in frames] == list(range(FRAMES))
    assert project.save_frame_annotations(video_id, 3, [_box(3)])["saved"] == 1
    assert project.video_annotations(video_id)["3"]["annotations"][0]["bbox"] == _box(3)["bbox"]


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
    assert job.wait(timeout=60)["result"] == {"frames": 9, "stored": 9}
    frames = project.video_annotations(video_id)
    tracked = {int(n): f["predictions"] for n, f in frames.items() if f["predictions"]}
    assert sorted(tracked) == list(range(3, 12))
    assert (
        tracked[7][0]["bbox"][0] == pytest.approx(_x(7)) and tracked[7][0]["origin"] == "tracker:interpolate"
    )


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
    frame = project.video_annotations(video_id)["5"]
    assert [p["origin"] for p in frame["predictions"]] == ["tracker:csrt"]
    assert len(frame["annotations"]) == 1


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
    tracked = project.video_annotations(video_id)["10"]["predictions"][0]
    assert abs(tracked["bbox"][0] - _x(10)) <= 4 and tracked["origin"] == "tracker:csrt"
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
    assert payload["isError"] and "not available" in payload["content"][0]["text"]


def test_set_frame_annotations_asks_first_then_corrects_the_frame(server, project):
    video_id = server["video_id"]
    tool = next(t for t in server["api"].get("/agent/tools").json() if t["name"] == "set_frame_annotations")
    assert tool["destructive"] and tool["scope"] == "write"
    project.save_frame_annotations(video_id, 4, [{"label": "square", "bbox": [0, 0, 10, 10]}])

    dry = _tool(
        server, "set_frame_annotations", project="Moves", video_id=video_id, frame=4, annotations=[_box(4)]
    )
    assert dry["dry_run"] and dry["would_replace"][0]["bbox"] == [0, 0, 10, 10]
    assert project.video_annotations(video_id)["4"]["annotations"][0]["bbox"] == [0, 0, 10, 10]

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
    assert project.video_annotations(video_id)["4"]["annotations"][0]["bbox"] == _box(4)["bbox"]
