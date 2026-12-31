"""Boot VisioFirm with seeded projects for the browser sessions."""

import hashlib
import os
import sys
import threading
import time
from pathlib import Path

import httpx
import own_folders  # noqa: F401 - sets the folders before visiofirm is imported
import uvicorn
from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from visiofirm import preferences
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.inference.ocr import engines as ocr_engines
from visiofirm.services import similarity
from visiofirm.services.scenes import stored

# The OCR session runs on a deterministic in-process engine, so the browser
# suites never wait for a model download and always read the same text.
ocr_engines.resolve_ocr = lambda name: name
ocr_engines.load_engine = lambda name: FixedOcr()
# Nor for the weights of the similarity index.
similarity.embedder = lambda: FixedClip()

# Half the product's preview, so that a scene of half the points still has more to
# it: each is drawn four times a frame, which is slow without a GPU. With fewer
# than 80,000 points, one click no longer finds the crate.
stored.PREVIEW_POINTS = 75_000

# E2E_PORT lets two runs share a machine; the suites read VF_BASE / VF_LLM to match.
PORT = int(os.environ.get("E2E_PORT", "8940"))
FAKE_LLM_PORT = PORT + 1

# A scripted OpenAI-compatible model for the assistant session.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from tests.e2e import stand_in_plugin  # noqa: E402
from tests.e2e.fixed_clip import FixedClip  # noqa: E402
from tests.e2e.fixed_ocr import FixedOcr  # noqa: E402
from tests.e2e.inspected import create_app  # noqa: E402
from tests.e2e.pictures import photo, yard  # noqa: E402
from tests.fake_llm import FakeLLM  # noqa: E402
from tests.turned_pictures import turned  # noqa: E402

fake_llm = FakeLLM(port=FAKE_LLM_PORT).__enter__()

init_db()
# The annotator every session signs in as, the two the sharing session invites
# between, and one the security session changes the sign-in of.
for first, last, name in (
    ("Play", "Wright", "pwuser"),
    ("Mate", "Tester", "mate"),
    ("Out", "Sider", "outsider"),
    ("Key", "Keeper", "secuser"),
):
    create_user(first, last, name, f"{name}@test.local", "pw-secret", "acme")
    # Not new to the app: the offer of a tour is for the newcomers of the tour session.
    preferences.update_preferences(get_user_by_username(name).id, {"offer_tour": False})
for name in ("newcomer", "latecomer"):
    create_user("New", "Comer", name, f"{name}@test.local", "pw-secret", "acme")
key = generate_api_key(get_user_by_username("pwuser").id)

app = create_app(os.environ.get("E2E_DIST"))


@app.get("/dev/ui", include_in_schema=False)
def component_kit() -> HTMLResponse:
    """Every VisioFirm component on one page, for tests/e2e/component-kit.mjs; served by this test server only."""
    return HTMLResponse(Path(__file__).with_name("ui_kit.html").read_text(encoding="utf-8"))


@app.get("/dev/turned/{orientation}/{file}", include_in_schema=False)
def turned_photo(orientation: int, file: str) -> Response:
    kind = {"jpg": "jpeg"}.get(ending := file.rpartition(".")[2], ending)
    return Response(turned(orientation, kind.upper()), media_type=f"image/{kind}")


app.include_router(stand_in_plugin.router)

# The Webhooks session's local receiver: records signed POSTs and can answer 200 or 500.
_webhook_sink: dict[str, object] = {"requests": [], "status": 200}


@app.post("/dev/webhook-sink", include_in_schema=False)
async def webhook_sink(request: Request) -> JSONResponse:
    body = await request.body()
    requests: list[dict[str, object]] = _webhook_sink["requests"]  # type: ignore[assignment]
    requests.append(
        {
            "headers": {key.lower(): value for key, value in request.headers.items()},
            "body": body.decode("utf-8", "replace"),
        }
    )
    status = int(_webhook_sink["status"])  # type: ignore[arg-type]
    return JSONResponse({"ok": status == 200}, status_code=status)


@app.post("/dev/webhook-sink/config", include_in_schema=False)
async def webhook_sink_config(request: Request) -> dict[str, object]:
    data = await request.json()
    _webhook_sink["status"] = int(data.get("status", 200))
    if data.get("reset"):
        _webhook_sink["requests"] = []
    return {"status": _webhook_sink["status"], "requests": _webhook_sink["requests"]}


@app.get("/dev/webhook-sink/requests", include_in_schema=False)
def webhook_sink_requests() -> dict[str, object]:
    return _webhook_sink


srv = uvicorn.Server(uvicorn.Config(app=app, host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=srv.run, daemon=True).start()

c = httpx.Client(
    base_url=f"http://127.0.0.1:{PORT}/api/v1", headers={"Authorization": f"Bearer {key}"}, timeout=120
)
for _ in range(60):
    try:
        if c.get("/health").status_code == 200:
            break
    except Exception:
        time.sleep(0.5)


def send(upload: str, name: str, data: bytes) -> None:
    """Upload a file in chunks, as the browser does: it fits in one."""
    file = {"file_id": name.replace(".", "-")}
    c.put(f"/uploads/{upload}/chunks", files={"chunk": (name, data)}, data={**file, "chunk_index": 0})
    whole = {**file, "filename": name, "total_chunks": 1, "checksum": hashlib.md5(data).hexdigest()}
    c.post(f"/uploads/{upload}/files", data=whole).raise_for_status()


up = c.post("/uploads").json()["upload_id"]
for i in range(5):
    send(up, f"shot{i}.png", photo(i))
r = c.post(
    "/projects",
    json={
        "name": "PlaywrightDemo",
        "description": "browser session",
        "setup_type": "Bounding Box",
        "classes": ["circle", "square"],
        "upload_id": up,
    },
)


# A striped red square moving right, a blue disc standing still: 20 frames of H.264 with
# B-frames, as cameras and phones record. A file, as OpenCV's Linux wheels cannot write it.
CLIP = (Path(__file__).parent / "clip.mp4").read_bytes()


video_project = "none"
try:
    # Three clips, so the editor's video list has something to scroll through.
    up = c.post("/uploads").json()["upload_id"]
    for name in ("clip.mp4", "clip2.mp4", "clip3.mp4"):
        send(up, name, CLIP)
    v = c.post(
        "/projects",
        json={
            "name": "VideoDemo",
            "description": "video session",
            "setup_type": "Video Detection",
            # Enough labels that the list scrolls and the search has work to do.
            "classes": ["box", "blob", *(f"part {n:02d}" for n in range(38))],
            "upload_id": up,
            "target_fps": 5,
        },
    )
    video_project = v.json().get("name", "failed")
except Exception as exc:  # noqa: BLE001 - the image session still runs
    print(f"video project skipped: {exc}", flush=True)


# The W14b fields session: the pack-picks template on a clip with metadata.
fields_video = "none"
try:
    import json

    up = c.post("/uploads").json()["upload_id"]
    send(up, "fields.mp4", CLIP)
    meta = json.dumps({"fields.mp4": {"device": "TC52", "site": "Daytona"}}).encode()
    send(up, "metadata.json", meta)
    made = c.post(
        "/projects",
        json={
            "name": "FieldsVideo",
            "description": "fields session",
            "template": "count_video_events",
            "upload_id": up,
            "target_fps": 5,
        },
    )
    fields_video = made.json().get("name", "failed")
except Exception as exc:  # noqa: BLE001 - the fields session reports it
    print(f"fields video project skipped: {exc}", flush=True)


# The W5v session: video tracks, per-track and per-frame attributes, and video keypoints.
try:
    for project_name, setup, class_name, skeleton in (
        ("VideoTracks", "Video Detection", "box", None),
        (
            "VideoPose",
            "Video Keypoints",
            "person",
            {
                "name": "Marker",
                "points": [
                    {"name": "top_left"},
                    {"name": "top_right"},
                    {"name": "bottom_right"},
                    {"name": "bottom_left"},
                ],
                "edges": [[0, 1], [1, 2], [2, 3], [3, 0], [0, 2]],
                "flip": [[0, 1], [2, 3]],
            },
        ),
    ):
        up = c.post("/uploads").json()["upload_id"]
        name = f"{project_name.lower()}.mp4"
        send(up, name, CLIP)
        c.post(
            "/projects",
            json={
                "name": project_name,
                "description": "video tracks session",
                "setup_type": setup,
                "classes": [class_name],
                "upload_id": up,
                "target_fps": 5,
            },
        )
        attrs = [
            {
                "key": "role",
                "type": "select",
                "options": ["Passenger", "Driver"],
                "scope": "track",
                "default": "Passenger",
            },
            {
                "key": "activity",
                "type": "select",
                "options": ["Sitting", "Standing", "Walking"],
                "scope": "frame",
            },
            {"key": "occluded", "type": "bool", "scope": "frame", "hotkey": "1"},
        ]
        body = {"attributes": attrs}
        if skeleton is not None:
            body["skeleton"] = skeleton
        c.put(f"/projects/{project_name}/classes/{class_name}/schema", json=body)
except Exception as exc:  # noqa: BLE001 - the other sessions still run
    print(f"video tracks project skipped: {exc}", flush=True)


up = c.post("/uploads").json()["upload_id"]
for i in range(2):
    send(up, f"yard{i}.png", yard(i))
three_d = (
    c.post(
        "/projects",
        json={
            "name": "Yard3D",
            "description": "3D session",
            "setup_type": "3D Bounding Box",
            "classes": ["car", "forklift"],
            "upload_id": up,
        },
    )
    .json()
    .get("name", "failed")
)

# The semantic session's label maps: the same shapes, a class for every pixel.
up = c.post("/uploads").json()["upload_id"]
c.post(
    f"/uploads/{up}/batch",
    files=[("files", (f"street{i}.png", photo(10 + i))) for i in range(2)],
)
semantic_project = (
    c.post(
        "/projects",
        json={
            "name": "Streets",
            "description": "semantic session",
            "setup_type": "Semantic Segmentation",
            "classes": ["disc", "block", "ground"],
            "upload_id": up,
        },
    )
    .json()
    .get("name", "failed")
)

# The tasks session: one image project asking for boxes, outlines and the picture's class.
up = c.post("/uploads").json()["upload_id"]
c.post(f"/uploads/{up}/batch", files=[("files", (f"corner{i}.png", photo(20 + i))) for i in range(2)])
tasks_project = (
    c.post(
        "/projects",
        json={
            "name": "Corners",
            "description": "tasks session",
            "setup_type": "Multi-task",
            "tasks": [
                {"key": "objects", "type": "box", "name": "Objects", "classes": ["disc", "block"]},
                {"key": "outlines", "type": "polygon", "name": "Outlines", "classes": ["disc"]},
                {"key": "weather", "type": "classification", "name": "Weather", "classes": ["sunny", "rain"]},
            ],
            "upload_id": up,
        },
    )
    .json()
    .get("name", "failed")
)

# The W5 session: keypoints with a skeleton and attributes, polylines and points.
up = c.post("/uploads").json()["upload_id"]
c.post(f"/uploads/{up}/batch", files=[("files", (f"posegallery{i}.png", photo(40 + i))) for i in range(2)])
w5_project = (
    c.post(
        "/projects",
        json={
            "name": "PoseGallery",
            "description": "keypoints and attributes session",
            "setup_type": "Multi-task",
            "tasks": [
                {"key": "pose", "type": "keypoints", "name": "Pose", "classes": ["person"]},
                {"key": "lines", "type": "polyline", "name": "Lines", "classes": ["route"]},
                {"key": "dots", "type": "point", "name": "Dots", "classes": ["dot"]},
            ],
            "upload_id": up,
        },
    )
    .json()
    .get("name", "failed")
)
if w5_project != "failed":
    c.put(
        f"/projects/{w5_project}/classes/person/schema",
        params={"task": "pose"},
        json={
            "attributes": [
                {"key": "occluded", "type": "bool", "hotkey": "1"},
                {"key": "activity", "type": "select", "options": ["Standing", "Walking"], "required": True},
                {"key": "carrying", "type": "multi", "options": ["newspaper", "bag"]},
                {"key": "note", "type": "text"},
            ],
            "skeleton": "coco17",
        },
    )

# One project per image preset the other sessions leave out, for the tasks session.
for preset, setup in (
    ("PresetObb", "Oriented Bounding Box"),
    ("PresetSeg", "Segmentation"),
    ("PresetCls", "Classification"),
):
    up = c.post("/uploads").json()["upload_id"]
    c.post(f"/uploads/{up}/batch", files=[("files", ("one.png", photo(30)))])
    c.post(
        "/projects", json={"name": preset, "setup_type": setup, "classes": ["disc", "block"], "upload_id": up}
    )

# Two synthetic rooms for the 3D scene session, when the scenes extra is installed.
scenes_project = "none"
try:
    from tests.scene_fixtures import camera_scan, ply_bytes, room

    up = c.post("/uploads").json()["upload_id"]
    for i in range(2):
        # The second as a depth camera tilted down at it saves it: no axis of the file is up.
        points, colours = room(100_000, seed=i)
        send(up, f"room{i}.ply", ply_bytes(camera_scan(points) if i else points, colours))
    made = c.post(
        "/projects",
        json={
            "name": "Room3D",
            "description": "3D scene session",
            "setup_type": "3D Scene",
            "classes": ["crate", "drum"],
            "upload_id": up,
        },
    )
    scenes_project = made.json().get("name", made.text)
except Exception as exc:  # noqa: BLE001 - the scenes extra may be absent; the other sessions still run
    print(f"scene project skipped: {exc}", flush=True)

# The measurements: E2E_LARGE is the images of a copy of the demo project, E2E_OBJECTS the boxes of its first three.
large = int(os.environ.get("E2E_LARGE", "0"))
if large:
    from tests.e2e.seed_large import seed_large

    up = c.post("/uploads").json()["upload_id"]
    data = photo(0)
    c.post(f"/uploads/{up}/batch", files=[("files", ("seed.png", data))])
    c.post(
        "/projects",
        json={
            "name": "Large",
            "setup_type": "Bounding Box",
            "classes": ["circle", "square"],
            "upload_id": up,
        },
    )
    started = time.perf_counter()
    seed_large("Large", large, int(os.environ.get("E2E_OBJECTS", "0")))
    print(f"seeded Large with {large} images in {time.perf_counter() - started:.1f}s", flush=True)

# The OCR session: the Text recognition preset, two pictures, and sign0.png's
# lines -- one accepted annotation and two predictions (one sure, one unsure).
up = c.post("/uploads").json()["upload_id"]
c.post(f"/uploads/{up}/batch", files=[("files", (f"sign{i}.png", photo(40 + i))) for i in range(2)])
PRINTED = {"language": "en", "script": "printed", "legibility": "legible", "granularity": "line"}
ocr_project = (
    c.post(
        "/projects",
        json={
            "name": "Signs",
            "description": "ocr session",
            "setup_type": "Text Recognition (OCR)",
            "classes": ["text", "phone number", "address"],
            "ocr_language": "en",
            "upload_id": up,
        },
    )
    .json()
    .get("name", "failed")
)
try:
    c.put(
        f"/projects/{ocr_project}/images/sign0.png/annotations",
        json={
            "annotations": [
                {
                    "label": "address",
                    "bbox": [40, 150, 200, 24],
                    "text": "Main St",
                    "reading_order": 3,
                    "text_meta": PRINTED,
                }
            ]
        },
    ).raise_for_status()
    c.put(
        f"/projects/{ocr_project}/images/sign0.png/predictions",
        json={
            "predictions": [
                {
                    "label": "text",
                    "bbox": [40, 30, 220, 28],
                    "text": "60606",
                    "reading_order": 1,
                    "confidence": 0.96,
                    "origin": "model:rapidocr",
                    "text_meta": {**PRINTED, "confidence": 0.96},
                },
                {
                    "label": "text",
                    "bbox": [40, 90, 240, 26],
                    "text": "CONSTRUCTION",
                    "reading_order": 2,
                    "confidence": 0.62,
                    "origin": "model:rapidocr",
                    "text_meta": {**PRINTED, "confidence": 0.62},
                },
            ],
            "replace": True,
        },
    ).raise_for_status()
except Exception as exc:  # noqa: BLE001 - the OCR session reports it and the others still run
    print(f"ocr seed failed: {exc}", flush=True)

# The Incidents session: a few incidents of every source but the browser's, which it makes itself.
from tests.e2e.seed_incidents import seed_incidents  # noqa: E402

seed_incidents(app, "PlaywrightDemo")

print(
    f"READY project={r.json()['name']} images={r.json()['image_count']} "
    f"video={video_project} fields_video={fields_video} three_d={three_d} scenes={scenes_project} "
    f"semantic={semantic_project} tasks={tasks_project} w5={w5_project} ocr={ocr_project} "
    f"port={PORT} fake_llm={fake_llm.base_url}",
    flush=True,
)
try:
    while True:
        time.sleep(3600)
except KeyboardInterrupt:
    srv.should_exit = True
