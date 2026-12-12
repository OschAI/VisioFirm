"""End-to-end coverage of the API the browser front-end calls.

Every endpoint here corresponds to a call site in ``static/js``: the UI talks
only to ``/api/v1`` now, so exercising this surface is what proves a refactor
preserved behaviour. The three server-rendered pages are checked too, since
they are the only HTML the server still produces.

Marked ``slow`` because it boots a real server and writes real files.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import os
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

pytestmark = pytest.mark.slow

PORT = int(os.environ.get("VISIOFIRM_TEST_PORT", "8911"))
BASE = f"http://127.0.0.1:{PORT}"


def _png(seed: int, size: tuple[int, int] = (96, 128)) -> bytes:
    buffer = io.BytesIO()
    rng = np.random.default_rng(seed)
    Image.fromarray(rng.integers(0, 255, (*size, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def server(cache_dir: Path):
    """A running app plus an API-key client and a cookie client."""
    import httpx
    import uvicorn

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Test", "User", "testuser", "test@local", "pw", "acme")
    key = generate_api_key(get_user_by_username("testuser").id)

    app = visiofirm.create_app()
    uvicorn_server = uvicorn.Server(uvicorn.Config(app=app, host="127.0.0.1", port=PORT, log_level="error"))
    threading.Thread(target=uvicorn_server.run, daemon=True).start()

    api = httpx.Client(base_url=f"{BASE}/api/v1", headers={"Authorization": f"Bearer {key}"}, timeout=180)
    for _ in range(60):
        try:
            if api.get("/health").status_code == 200:
                break
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
    else:
        pytest.fail("server did not start")

    pages = httpx.Client(base_url=BASE, timeout=180, follow_redirects=False)
    token = pages.post("/auth/login", data={"identifier": "testuser", "password": "pw"})
    pages.cookies.set("access_token", token.cookies.get("access_token"))

    yield api, pages
    uvicorn_server.should_exit = True


@pytest.fixture(scope="module")
def api(server):
    return server[0]


@pytest.fixture(scope="module")
def pages(server):
    return server[1]


def _upload(api, files: list[tuple[str, bytes]]) -> str:
    """Push files through the resumable endpoints, as the browser does."""
    upload_id = api.post("/uploads").json()["upload_id"]
    for index, (name, data) in enumerate(files):
        half = len(data) // 2 or len(data)
        parts = [data[:half], data[half:]] if data[half:] else [data]
        for chunk_index, part in enumerate(parts):
            assert (
                api.put(
                    f"/uploads/{upload_id}/chunks",
                    files={"chunk": (name, part)},
                    data={"file_id": f"f{index}", "chunk_index": chunk_index},
                ).status_code
                == 200
            )
        assert (
            api.post(
                f"/uploads/{upload_id}/files",
                data={
                    "file_id": f"f{index}",
                    "filename": name,
                    "total_chunks": len(parts),
                    "checksum": hashlib.md5(data).hexdigest(),
                },
            ).status_code
            == 200
        )
    return upload_id


@pytest.fixture(scope="module")
def project(api) -> str:
    upload_id = _upload(api, [(f"img{i}.png", _png(i)) for i in range(4)])
    response = api.post(
        "/projects",
        json={
            "name": "Fixture",
            "description": "d",
            "setup_type": "Bounding Box",
            "classes": ["car", "bus"],
            "upload_id": upload_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["name"]


# -------------------------------------------------------------------- server


def test_health_and_capabilities(api):
    assert api.get("/health").json()["status"] == "ok"
    assert "device" in api.get("/devices").json()
    assert any(s["name"] == "sam2" for s in api.get("/models").json()["segmenters"])


def test_account(api):
    assert api.get("/me").json()["username"] == "testuser"


def test_unauthenticated_is_rejected():
    import httpx

    assert httpx.get(f"{BASE}/api/v1/projects").status_code == 401


# ------------------------------------------------------------------- uploads


def test_upload_rejects_a_corrupted_file(api):
    upload_id = api.post("/uploads").json()["upload_id"]
    api.put(
        f"/uploads/{upload_id}/chunks",
        files={"chunk": ("x.png", b"abc")},
        data={"file_id": "g", "chunk_index": 0},
    )
    response = api.post(
        f"/uploads/{upload_id}/files",
        data={"file_id": "g", "filename": "x.png", "total_chunks": 1, "checksum": "deadbeef"},
    )
    assert response.status_code == 400


def test_upload_reports_which_chunks_are_missing(api):
    upload_id = api.post("/uploads").json()["upload_id"]
    api.put(
        f"/uploads/{upload_id}/chunks",
        files={"chunk": ("x.png", b"abc")},
        data={"file_id": "g", "chunk_index": 0},
    )
    response = api.post(
        f"/uploads/{upload_id}/files", data={"file_id": "g", "filename": "x.png", "total_chunks": 4}
    )
    assert response.status_code == 400
    assert response.json()["context"]["missing_chunks"] == [1, 2, 3]


def test_upload_id_cannot_escape_its_directory(api):
    assert api.get("/uploads/..%2F..%2Fetc").status_code in (400, 404)


# ------------------------------------------------------------------ projects


def test_project_created_from_upload(api, project):
    detail = api.get(f"/projects/{project}").json()
    assert detail["image_count"] == 4
    assert detail["classes"] == ["car", "bus"]


def test_suggest_name_is_reachable(api):
    assert api.get("/projects/suggest-name").json()["name"]


def test_classes_round_trip(api, project):
    api.post(f"/projects/{project}/classes", json={"classes": ["truck"]})
    assert api.get(f"/projects/{project}/classes").json() == ["car", "bus", "truck"]


def test_style_round_trip(api, project, pages):
    api.put(f"/projects/{project}/style", json={"style": {"lineWidth": 3}})
    assert "lineWidth" in pages.get(f"/annotation/{project}").text


def test_import_adds_new_images(api, project):
    upload_id = _upload(api, [(f"extra{i}.png", _png(50 + i)) for i in range(2)])
    body = api.post(f"/projects/{project}/imports", json={"upload_id": upload_id}).json()
    assert body["new_images"] == 2


# --------------------------------------------------------------- annotations


def test_annotations_round_trip(api, project):
    assert (
        api.put(
            f"/projects/{project}/images/img0.png/annotations",
            json={"annotations": [{"label": "car", "bbox": [4, 4, 30, 20]}]},
        ).status_code
        == 200
    )
    body = api.get(f"/projects/{project}/images/img0.png/annotations").json()
    assert body["reviewed"] is True
    assert body["annotations"][0]["label"] == "car"
    assert body["annotations"][0]["bbox"] == [4.0, 4.0, 30.0, 20.0]


def test_annotator_attribution_reaches_the_page(api, project, pages):
    """Initials beside a thumbnail come from the reviewer recorded on save."""
    api.put(
        f"/projects/{project}/images/img0.png/annotations",
        json={"annotations": [{"label": "car", "bbox": [4, 4, 30, 20]}]},
    )
    assert "T.U" in pages.get(f"/annotation/{project}").text


def test_statistics_follow_annotations(api, project):
    stats = api.get(f"/projects/{project}/statistics").json()
    assert stats["annotated_images"] >= 1
    assert "car" in stats["class_distribution"]


def test_images_can_be_filtered_by_annotation_state(api, project):
    annotated = api.get(f"/projects/{project}/images", params={"annotated": "true"}).json()
    assert [i["filename"] for i in annotated] == ["img0.png"]


@pytest.mark.parametrize(
    "setup,classes,payload,expected",
    [
        (
            "Segmentation",
            ["road", "sky"],
            {"label": "road", "segmentation": [[0, 0, 40, 0, 40, 40]]},
            "polygon",
        ),
        (
            "Oriented Bounding Box",
            ["ship"],
            {"label": "ship", "bbox": [2, 2, 20, 10], "rotation": 30},
            "obbox",
        ),
        ("Classification", ["cat", "dog"], {"label": "cat"}, "classification"),
    ],
)
def test_every_geometry_round_trips(api, pages, setup, classes, payload, expected):
    name = setup.replace(" ", "")
    upload_id = _upload(api, [("img0.png", _png(21))])
    assert (
        api.post(
            "/projects", json={"name": name, "setup_type": setup, "classes": classes, "upload_id": upload_id}
        ).status_code
        == 201
    )
    assert pages.get(f"/annotation/{name}").status_code == 200
    api.put(f"/projects/{name}/images/img0.png/annotations", json={"annotations": [payload]})
    stored = api.get(f"/projects/{name}/images/img0.png/annotations").json()["annotations"][0]
    assert stored["type"] == expected
    if expected == "obbox":
        assert stored["rotation"] == 30


# ----------------------------------------------------------------- transfers


@pytest.mark.parametrize("fmt", ["YOLO", "COCO", "PASCAL_VOC", "CSV", "MASK"])
def test_export_formats(api, project, fmt):
    response = api.post(
        f"/projects/{project}/exports",
        json={"format": fmt, "split_choices": ["train"], "split_ratios": {"train": 100}},
    )
    assert response.status_code == 200 and len(response.content) > 0


def test_archive_and_delete_images(api, project):
    assert api.post(f"/projects/{project}/images/archive", json={"images": ["img1.png"]}).status_code == 200
    body = api.request("DELETE", f"/projects/{project}/images", json={"images": ["img3.png"]}).json()
    assert body["deleted"] == 1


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


def test_video_export(api, video_project):
    assert (
        api.post(
            f"/projects/{video_project}/exports",
            json={"format": "COCO_VIDEO", "split_choices": ["train"], "split_ratios": {"train": 100}},
        ).status_code
        == 200
    )


# ------------------------------------------------------------------- the UI


@pytest.mark.parametrize("path", ["/auth/login", "/auth/register", "/auth/reset_password"])
def test_public_pages_render(pages, path):
    response = pages.get(path)
    assert response.status_code == 200 and "<html" in response.text.lower()


def test_private_pages_render(pages, project):
    assert pages.get("/dashboard/").status_code == 200
    page = pages.get(f"/annotation/{project}")
    assert page.status_code == 200 and "img0.png" in page.text


# ------------------------------------------------------------------- jobs


@pytest.mark.skipif(importlib.util.find_spec("ultralytics") is None, reason="needs the inference extra")
def test_preannotation_runs_as_a_job(api, project):
    job = api.post(
        f"/projects/{project}/predictions",
        json={"mode": "custom-model", "model": "yolov8n.pt", "device": "cpu", "box_threshold": 0.3},
    ).json()
    for _ in range(180):
        state = api.get(f"/jobs/{job['id']}").json()
        if state["state"] in ("completed", "failed"):
            break
        time.sleep(1)
    assert state["state"] == "completed", state


def test_accept_predictions(api, project):
    body = api.post(f"/projects/{project}/predictions/accept", json={"min_confidence": 0.3}).json()
    assert "accepted" in body


def test_project_can_be_deleted(api, project):
    assert api.delete(f"/projects/{project}").status_code == 204


def test_a_password_cannot_be_changed_without_the_current_one(pages):
    """The form once set any account's password from its name alone."""
    from visiofirm.models.user import create_user, get_user_by_username
    from visiofirm.passwords import verify_password

    create_user("Reset", "Target", "resettarget", "resettarget@test.local", "original-pw", "acme")

    def change(current: str):
        return pages.post(
            "/auth/reset_password",
            follow_redirects=False,
            data={
                "identifier": "resettarget",
                "current_password": current,
                "password": "taken-over",
                "password_confirm": "taken-over",
            },
        )

    refused = change("a guess")
    assert refused.status_code == 303 and "flash=error" in refused.headers["location"]
    assert verify_password("original-pw", get_user_by_username("resettarget").password_hash)

    accepted = change("original-pw")
    assert "flash=success" in accepted.headers["location"]
    assert verify_password("taken-over", get_user_by_username("resettarget").password_hash)
