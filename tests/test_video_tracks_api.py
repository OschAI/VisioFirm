"""Video tracks and keypoint tracking over the API."""

from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from pathlib import Path

import pytest
from video_track_fixtures import ATTRS, _write_clip


# ----------------------------------------------------------------------- API
@pytest.fixture(scope="module")
def api_client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    try:
        create_user("Track", "Api", "trackapi", "trackapi@test.local", "pw", "acme")
    except Exception:  # noqa: BLE001 - the row survives in a long-lived test cache
        pass
    key = generate_api_key(get_user_by_username("trackapi").id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


@pytest.fixture(scope="module")
def api_project(api_client):
    from visiofirm.config import get_settings

    clip2 = Path(get_settings().tmp_dir) / f"track-api-box-{uuid.uuid4().hex[:6]}.mp4"
    _write_clip(clip2)
    data = clip2.read_bytes()
    upload = api_client.post("/uploads").json()["upload_id"]
    api_client.put(
        f"/uploads/{upload}/chunks",
        files={"chunk": ("clip.mp4", data)},
        data={"file_id": "v", "chunk_index": 0},
    )
    api_client.post(
        f"/uploads/{upload}/files",
        data={
            "file_id": "v",
            "filename": "clip.mp4",
            "total_chunks": 1,
            "checksum": hashlib.md5(data).hexdigest(),
        },
    )
    made = api_client.post(
        "/projects",
        json={
            "name": f"TrackApi{uuid.uuid4().hex[:4]}",
            "setup_type": "Video Detection",
            "classes": ["car", "truck"],
            "upload_id": upload,
        },
    )
    assert made.status_code == 201, made.text
    folder = made.json()["name"]
    schema = api_client.put(
        f"/projects/{folder}/classes/car/schema",
        json={"attributes": ATTRS},
    )
    assert schema.status_code == 200, schema.text
    video_id = api_client.get(f"/projects/{folder}/videos").json()[0]["id"]

    # A Video Keypoints project with its own clip, a skeleton and attributes.
    upload = api_client.post("/uploads").json()["upload_id"]
    api_client.put(
        f"/uploads/{upload}/chunks",
        files={"chunk": ("pose.mp4", data)},
        data={"file_id": "p", "chunk_index": 0},
    )
    api_client.post(
        f"/uploads/{upload}/files",
        data={
            "file_id": "p",
            "filename": "pose.mp4",
            "total_chunks": 1,
            "checksum": hashlib.md5(data).hexdigest(),
        },
    )
    made = api_client.post(
        "/projects",
        json={
            "name": f"TrackPose{uuid.uuid4().hex[:4]}",
            "setup_type": "Video Keypoints",
            "classes": ["person"],
            "upload_id": upload,
        },
    )
    assert made.status_code == 201, made.text
    pose_folder = made.json()["name"]
    schema = api_client.put(
        f"/projects/{pose_folder}/classes/person/schema",
        json={"attributes": ATTRS, "skeleton": "coco17"},
    )
    assert schema.status_code == 200, schema.text
    pose_video = api_client.get(f"/projects/{pose_folder}/videos").json()[0]["id"]
    return {"folder": folder, "video_id": video_id, "pose_folder": pose_folder, "pose_video": pose_video}


def _wait_job(client, job: dict) -> dict:
    for _ in range(240):
        status = client.get(f"/jobs/{job['id']}", params={"wait": 1}).json()
        if status["state"] in ("completed", "failed", "cancelled"):
            return status
    raise AssertionError("job did not finish")


def test_api_tracks_and_per_frame_attributes(api_client, api_project):
    folder, video_id = api_project["folder"], api_project["video_id"]
    base = f"/projects/{folder}"
    created = api_client.post(
        f"{base}/videos/{video_id}/tracks",
        json={"label": "car", "attributes": {"role": "Driver"}},
    )
    assert created.status_code == 201, created.text
    track = created.json()
    assert track["label"] == "car" and track["attributes"] == {"role": "Driver"}

    # Frame saves keep the track id, move per-track values to the track and keep frame values.
    for frame, activity in ((0, "Sitting"), (10, "Sitting"), (19, "Standing")):
        saved = api_client.put(
            f"{base}/videos/{video_id}/frames/{frame}/annotations",
            json={
                "annotations": [
                    {
                        "label": "car",
                        "bbox": [40 + 5 * frame, 40, 30, 30],
                        "track_id": track["id"],
                        "attributes": {"activity": activity, "role": "Passenger"},
                    }
                ]
            },
        )
        assert saved.status_code == 200, saved.text
    every = api_client.get(f"{base}/videos/{video_id}/annotations").json()
    assert every["0"]["annotations"][0]["track_id"] == track["id"]
    assert every["0"]["annotations"][0]["attributes"] == {"activity": "Sitting"}
    tracks = api_client.get(f"{base}/videos/{video_id}/tracks").json()
    assert tracks[0]["attributes"] == {"role": "Passenger"}

    changed = api_client.patch(
        f"{base}/tracks/{track['id']}/attributes",
        json={"key": "activity", "value": "Walking", "from_frame": 10, "until": "next"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["frames"] == [10] and changed.json()["scope"] == "frame"
    every = api_client.get(f"{base}/videos/{video_id}/annotations").json()
    assert every["10"]["annotations"][0]["attributes"]["activity"] == "Walking"
    assert every["19"]["annotations"][0]["attributes"]["activity"] == "Standing"
    track_scope = api_client.patch(
        f"{base}/tracks/{track['id']}/attributes",
        json={"key": "role", "value": "Driver"},
    )
    assert track_scope.status_code == 200 and track_scope.json()["scope"] == "track"
    patched = api_client.patch(f"{base}/tracks/{track['id']}", json={"label": "truck"})
    assert patched.status_code == 200 and patched.json()["label"] == "truck"
    every = api_client.get(f"{base}/videos/{video_id}/annotations").json()
    assert every["0"]["annotations"][0]["label"] == "truck"
    restored_track = api_client.patch(
        f"{base}/tracks/{track['id']}", json={"label": "car", "attributes": {"role": "Driver"}}
    )
    assert restored_track.status_code == 200, restored_track.text
    assert restored_track.json()["attributes"] == {"role": "Driver"}
    # A later frame save sending only frame-scoped values does not reset the track's role.
    saved = api_client.put(
        f"{base}/videos/{video_id}/frames/5/annotations",
        json={
            "annotations": [
                {
                    "label": "car",
                    "bbox": [65, 40, 30, 30],
                    "track_id": track["id"],
                    "attributes": {"activity": "Sitting"},
                }
            ]
        },
    )
    assert saved.status_code == 200, saved.text
    tracks = api_client.get(f"{base}/videos/{video_id}/tracks").json()
    assert next(t for t in tracks if t["id"] == track["id"])["attributes"] == {"role": "Driver"}
    # A tracked annotation cannot be relabelled one frame at a time.
    annotation = api_client.get(f"{base}/videos/{video_id}/annotations").json()["5"]["annotations"][0]
    relabel = api_client.patch(f"{base}/annotations/{annotation['id']}", json={"label": "truck"})
    assert relabel.status_code == 400 and "track" in relabel.json()["detail"].lower()


def test_api_keypoint_tracking_and_exports(api_client, api_project):
    folder, video_id = api_project["pose_folder"], api_project["pose_video"]
    base = f"/projects/{folder}"

    def frame_pose(frame: int) -> dict:
        x = 12 + 4 * frame
        points = [[x + 5 + (i % 5) * 6, 44 + (i // 5) * 6, 0 if i == 16 else 2] for i in range(17)]
        return {
            "label": "person",
            "keypoints": points,
            "attributes": {"activity": "Sitting"},
        }

    for frame in (0, 12):
        saved = api_client.put(
            f"{base}/videos/{video_id}/frames/{frame}/annotations",
            json={"annotations": [frame_pose(frame)]},
        )
        assert saved.status_code == 200, saved.text
    seeds = [{**frame_pose(n), "keyframe_frame": n} for n in (0, 12)]
    started = api_client.post(
        f"{base}/videos/{video_id}/tracking",
        json={
            "kind": "keypoints",
            "method": "flow",
            "start_frame": 0,
            "end_frame": 12,
            "annotations": seeds,
        },
    )
    assert started.status_code == 202, started.text
    done = _wait_job(api_client, started.json())
    assert done["state"] == "completed", done
    every = api_client.get(f"{base}/videos/{video_id}/annotations").json()
    pred = every["6"]["predictions"][0]
    assert pred["type"] == "keypoints" and pred["origin"] == "tracker:flow"
    assert pred["track_id"] is not None and len(pred["keypoints"]) == 17
    assert pred["attributes"] == {"activity": "Sitting"}

    started = api_client.post(
        f"{base}/videos/{video_id}/tracking",
        json={
            "kind": "keypoints",
            "method": "interpolate",
            "start_frame": 0,
            "end_frame": 12,
            "annotations": seeds,
        },
    )
    assert started.status_code == 202, started.text
    assert _wait_job(api_client, started.json())["state"] == "completed"

    exported = api_client.post(f"{base}/exports", json={"format": "COCO_VIDEO"})
    assert exported.status_code == 200, exported.text
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        coco = json.loads(archive.read("annotations/coco_video.json"))
    assert any("track_id" in a and "keypoints" in a for a in coco["annotations"])

    # Annotations survive the round trip on the keyframe and carry their track.
    again = api_client.get(f"{base}/videos/{video_id}/annotations").json()
    assert again["0"]["annotations"][0]["track_id"] is not None
