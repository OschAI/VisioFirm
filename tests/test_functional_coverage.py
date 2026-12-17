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
    thread = threading.Thread(target=uvicorn_server.run, daemon=True)
    thread.start()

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
    # Its shutdown closes the job pool of the one app, which the next module opens again.
    thread.join(timeout=10)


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


@pytest.mark.skipif(importlib.util.find_spec("torch") is None, reason="needs the inference extra")
def test_visiofirm_device_places_every_model(api, monkeypatch):
    """It used to reach depth only: detection, segmentation and tracking asked the hardware."""
    from visiofirm.config import get_settings
    from visiofirm.inference.device import DevicePolicy

    monkeypatch.setattr(get_settings(), "device", "cpu")
    # Every model resolves its device through "auto" unless a request names one.
    assert DevicePolicy.resolve("auto").device == "cpu"
    assert DevicePolicy.resolve().device == "cpu"
    assert api.get("/devices").json()["device"].startswith("cpu/")
    monkeypatch.setattr(get_settings(), "device", "mps")
    assert DevicePolicy.resolve("cpu").device == "cpu"  # an explicit choice still wins


@pytest.mark.skipif(importlib.util.find_spec("torch") is None, reason="needs the inference extra")
def test_visiofirm_torch_threads_is_applied(monkeypatch):
    """The documented setting was read by nothing."""
    import torch

    from visiofirm.config import get_settings
    from visiofirm.inference.device import DevicePolicy

    before = torch.get_num_threads()
    monkeypatch.setattr(get_settings(), "torch_threads", 1 if before != 1 else 2)
    try:
        DevicePolicy.resolve("cpu")
        assert torch.get_num_threads() == get_settings().torch_threads
    finally:
        torch.set_num_threads(before)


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


def _batch(api, upload_id: str, files: list[tuple[str, bytes]]) -> dict:
    response = api.post(f"/uploads/{upload_id}/batch", files=[("files", f) for f in files])
    assert response.status_code == 200, response.text
    return response.json()


def test_batch_upload_stores_good_files_and_explains_the_rest(api):
    upload_id = api.post("/uploads").json()["upload_id"]
    body = _batch(
        api,
        upload_id,
        [("a.png", _png(1)), ("labels.json", b"{}"), ("notes.exe", b"MZ"), ("..", b"x")],
    )
    assert [f["filename"] for f in body["stored"]] == ["a.png", "labels.json"]
    assert {r["filename"]: r["reason"] for r in body["rejected"]} == {
        "notes.exe": "unsupported file type",
        "..": "unsupported file type",
    }
    assert api.get(f"/uploads/{upload_id}").json()["files"] == {"a.png": len(_png(1)), "labels.json": 2}


def test_batch_upload_refuses_an_oversized_batch(api):
    upload_id = api.post("/uploads").json()["upload_id"]
    response = api.post(
        f"/uploads/{upload_id}/batch", files=[("files", (f"{i}.png", b"x")) for i in range(201)]
    )
    assert response.status_code == 400


def test_hundreds_of_images_import_in_batches(api):
    """The browser's path for a large folder: many small batches, then one import."""
    upload_id = api.post("/uploads").json()["upload_id"]
    images = [(f"many{i:03d}.png", _png(i, (24, 32))) for i in range(300)]
    for start in range(0, len(images), 50):
        assert not _batch(api, upload_id, images[start : start + 50])["rejected"]
    response = api.post(
        "/projects",
        json={"name": "Many", "setup_type": "Bounding Box", "classes": ["car"], "upload_id": upload_id},
    )
    assert response.status_code == 201, response.text
    assert response.json()["image_count"] == 300
    assert response.json()["rejected"] == []


def test_import_reports_files_it_could_not_use(api):
    import zipfile

    project = api.post(
        "/projects", json={"name": "Rejects", "setup_type": "Bounding Box", "classes": ["car"]}
    ).json()["name"]
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("set/zipped.png", _png(7))
        bundle.writestr("../escape.png", _png(8))
    upload_id = api.post("/uploads").json()["upload_id"]
    _batch(
        api,
        upload_id,
        [("broken.png", b"not an image"), ("clip.mp4", b"\x00"), ("bundle.zip", archive.getvalue())],
    )
    result = api.post(f"/projects/{project}/imports", json={"upload_id": upload_id}).json()
    assert result["new_images"] == 1
    assert {r["filename"]: r["reason"] for r in result["rejected"]} == {
        "broken.png": "not a readable image",
        "clip.mp4": "not a supported image format",
    }
    names = [i["filename"] for i in api.get(f"/projects/{project}/images").json()]
    assert "zipped.png" in names and "escape.png" not in names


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


def test_annotator_attribution_reaches_the_browser(api, project):
    """Initials beside a thumbnail come from the reviewer recorded on save."""
    api.put(
        f"/projects/{project}/images/img0.png/annotations",
        json={"annotations": [{"label": "car", "bbox": [4, 4, 30, 20]}]},
    )
    items = api.get(f"/projects/{project}/images/page", params={"search": "img0"}).json()["items"]
    assert items[0]["annotator"] == "T.U"


def test_statistics_follow_annotations(api, project):
    stats = api.get(f"/projects/{project}/statistics").json()
    assert stats["annotated_images"] >= 1
    assert "car" in stats["class_distribution"]


def test_images_can_be_filtered_by_annotation_state(api, project):
    annotated = api.get(f"/projects/{project}/images", params={"annotated": "true"}).json()
    assert [i["filename"] for i in annotated] == ["img0.png"]


def _walk(api, project: str, **params) -> list[str]:
    """Every filename, following the cursor two at a time."""
    names, cursor = [], None
    while True:
        page = api.get(
            f"/projects/{project}/images/page",
            params={**params, "limit": 2, **({"after": cursor} if cursor else {})},
        ).json()
        names += [item["filename"] for item in page["items"]]
        if not (cursor := page["next_cursor"]):
            return names


@pytest.mark.parametrize("order", ["id", "-id", "name", "-name"])
def test_image_pages_cover_the_project_once_in_order(api, project, order):
    everything = [i["filename"] for i in api.get(f"/projects/{project}/images", params={"limit": 0}).json()]
    walked = _walk(api, project, order=order)
    assert sorted(walked) == sorted(everything) and len(set(walked)) == len(walked)
    if order.lstrip("-") == "name":
        assert walked == sorted(everything, reverse=order.startswith("-"))
    # A jump by offset lands where walking does.
    jumped = api.get(
        f"/projects/{project}/images/page", params={"order": order, "offset": 2, "limit": 2}
    ).json()
    assert [i["filename"] for i in jumped["items"]] == walked[2:4]


def test_image_counts_and_status_filter_agree(api, project):
    counts = api.get(f"/projects/{project}/images/counts").json()
    assert (
        counts["total"]
        == counts["done"] + counts["pre_annotated"] + counts["unannotated"]
        == counts["matching"]
    )
    for status in ("done", "pre_annotated", "unannotated"):
        names = _walk(api, project, status=status)
        assert len(names) == counts[status]
        matching = api.get(f"/projects/{project}/images/counts", params={"status": status}).json()["matching"]
        assert matching == counts[status]
    assert "img0.png" in _walk(api, project, status="done")
    assert _walk(api, project, search="img0") == ["img0.png"]


def test_image_position_matches_the_walk(api, project):
    for order in ("id", "-name"):
        walked = _walk(api, project, order=order)
        for index, name in enumerate(walked):
            position = api.get(
                f"/projects/{project}/images/position", params={"filename": name, "order": order}
            )
            assert position.json()["index"] == index
    missing = api.get(f"/projects/{project}/images/position", params={"filename": "nope.png"}).json()
    assert missing["index"] is None


def test_thumbnails_are_small_cached_webp(api, project):
    url = api.get(f"/projects/{project}/images/page").json()["items"][0]["thumbnail"]
    assert "?v=" in url, "the URL must change when the image does"
    response = api.get(url.removeprefix("/api/v1"))
    assert response.status_code == 200 and response.headers["content-type"] == "image/webp"
    assert "immutable" in response.headers["cache-control"]
    assert max(Image.open(io.BytesIO(response.content)).size) <= 256
    again = api.get(url.removeprefix("/api/v1"), headers={"If-None-Match": response.headers["etag"]})
    assert again.status_code == 304
    assert api.get(f"/projects/{project}/images/nope.png/thumbnail").status_code == 404


def test_the_browser_never_lists_a_whole_project(api, project, pages):
    """The UI path is paged: the page carries no image list, pages are capped."""
    html = pages.get(f"/annotation/{project}").text
    assert "img1.png" not in html
    assert len(api.get(f"/projects/{project}/images/page", params={"limit": 1}).json()["items"]) == 1
    assert api.get(f"/projects/{project}/images/page", params={"limit": 501}).status_code == 422
    spec = api.get("/openapi.json").json()["paths"]["/api/v1/projects/{name}/images/page"]["get"]
    limit = next(p for p in spec["parameters"] if p["name"] == "limit")["schema"]
    assert limit["default"] == 100 and limit["maximum"] == 500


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


@pytest.mark.parametrize("fmt", ["KITTI_3D", "NUSCENES"])
def test_a_box_project_refuses_3d_export_formats(api, project, fmt):
    """A 2D box has no depth: these used to come back as an archive with no boxes in it."""
    response = api.post(f"/projects/{project}/exports", json={"format": fmt})
    assert response.status_code == 400
    assert response.json()["detail"] == f"Bounding Box projects cannot export as {fmt}"
    assert fmt not in response.json()["context"]["supported"]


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


@pytest.mark.skipif(importlib.util.find_spec("transformers") is None, reason="needs the inference extra")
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


# ------------------------------------------------------------------- the UI


@pytest.mark.parametrize("path", ["/auth/login", "/auth/register", "/auth/reset_password"])
def test_public_pages_render(pages, path):
    response = pages.get(path)
    assert response.status_code == 200 and "<html" in response.text.lower()


def test_private_pages_render(pages, project):
    assert pages.get("/dashboard/").status_code == 200
    page = pages.get(f"/annotation/{project}")
    assert page.status_code == 200 and project in page.text


# ------------------------------------------------------------------- jobs


def _finished(api, job: dict, seconds: int = 300) -> dict:
    for _ in range(seconds):
        state = api.get(f"/jobs/{job['id']}").json()
        if state["state"] in ("completed", "failed"):
            return state
        time.sleep(1)
    return state


@pytest.mark.skipif(importlib.util.find_spec("transformers") is None, reason="needs the inference extra")
def test_preannotation_runs_as_a_job(api, project):
    """RT-DETRv2 is the closed-set detector that needs no Ultralytics."""
    assert "rtdetr-v2-r18" in api.get("/models").json()["detectors"]["detect"]
    job = api.post(
        f"/projects/{project}/predictions",
        json={"mode": "custom-model", "model": "rtdetr-v2-r18", "device": "cpu", "box_threshold": 0.3},
    ).json()
    state = _finished(api, job)
    assert state["state"] == "completed", state
    # Counted per class, so a caller can report the run without reading
    # every image back.
    result = state["result"]
    assert sum(result["by_class"].values()) == result["predictions"], result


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
