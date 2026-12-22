"""Boot VisioFirm with seeded projects for the browser sessions."""

import hashlib
import io
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx
import numpy as np
import uvicorn
from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse
from PIL import Image, ImageDraw

import visiofirm

# The OCR session runs on a deterministic in-process engine, so the browser
# suites never wait for a model download and always read the same text.
from visiofirm.inference.ocr import OcrEngine, TextBox
from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db


class _E2EOcr(OcrEngine):
    name = "rapidocr"

    def _read(self, image: Image.Image, *, languages, granularity):
        width, height = image.size

        def box(x, y, w, h):
            return (x, y, x + w, y, x + w, y + h, x, y + h)

        if width < 600 or height < 400:
            return [
                TextBox(
                    "Read 60606",
                    0.94,
                    (2.0, 2.0, width - 4.0, max(6.0, min(height - 4.0, height * 0.6))),
                    box(2.0, 2.0, width - 4.0, max(6.0, min(height - 4.0, height * 0.6))),
                )
            ]
        return [
            TextBox("60606", 0.96, (8.0, 6.0, width - 16.0, 16.0), box(8.0, 6.0, width - 16.0, 16.0)),
            TextBox("Main St", 0.62, (8.0, 28.0, width - 16.0, 14.0), box(8.0, 28.0, width - 16.0, 14.0)),
        ]


_e2e_ocr = _E2EOcr()
import visiofirm.inference.ocr as _ocr_module  # noqa: E402
import visiofirm.services.ocr as _ocr_service  # noqa: E402

_ocr_module.load_engine = lambda name="auto": _e2e_ocr
_ocr_service.load_engine = lambda name="auto": _e2e_ocr

# E2E_PORT lets two runs share a machine; the suites read VF_BASE / VF_LLM to match.
PORT = int(os.environ.get("E2E_PORT", "8940"))
FAKE_LLM_PORT = PORT + 1

# The assistant session installs MCP clients: keep that in a throwaway home,
# never the developer's real agent configuration.
_mcp_home = tempfile.mkdtemp(prefix="vf-e2e-home-")
os.environ.setdefault("VISIOFIRM_MCP_HOME", _mcp_home)
for agent_dir in (".qwen", ".hermes"):
    os.makedirs(os.path.join(os.environ["VISIOFIRM_MCP_HOME"], agent_dir), exist_ok=True)

# A scripted OpenAI-compatible model for the assistant session.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from tests.fake_llm import FakeLLM  # noqa: E402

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
key = generate_api_key(get_user_by_username("pwuser").id)

app = visiofirm.create_app()


@app.get("/dev/ui", include_in_schema=False)
def component_kit() -> HTMLResponse:
    """Every VisioFirm component on one page, for tests/e2e/feedback.mjs; served by this test server only."""
    return HTMLResponse(Path(__file__).with_name("ui_kit.html").read_text(encoding="utf-8"))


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


def photo(seed: int) -> bytes:
    """Shapes a detector can actually find, so pre-annotation has something to do."""
    rng = np.random.default_rng(seed)
    img = Image.new("RGB", (640, 480), tuple(rng.integers(180, 240, 3).tolist()))
    d = ImageDraw.Draw(img)
    d.ellipse((80, 90, 300, 310), fill=(200, 40, 40))
    d.rectangle((360, 150, 580, 380), fill=(40, 70, 200))
    b = io.BytesIO()
    img.save(b, format="PNG")
    return b.getvalue()


up = c.post("/uploads").json()["upload_id"]
for i in range(5):
    data = photo(i)
    c.put(
        f"/uploads/{up}/chunks",
        files={"chunk": (f"shot{i}.png", data)},
        data={"file_id": f"f{i}", "chunk_index": 0},
    )
    c.post(
        f"/uploads/{up}/files",
        data={
            "file_id": f"f{i}",
            "filename": f"shot{i}.png",
            "total_chunks": 1,
            "checksum": hashlib.md5(data).hexdigest(),
        },
    )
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


def clip(path: str, shade: int = 220) -> None:
    """A short H.264 clip: a red square moving right, a blue disc standing still.

    Chromium will not play OpenCV's mp4v fourcc.
    """
    import subprocess
    import tempfile

    import cv2

    frames = tempfile.mkdtemp()
    for i in range(20):
        frame = np.full((240, 320, 3), shade, dtype=np.uint8)
        cv2.rectangle(frame, (40 + i * 5, 60), (140 + i * 5, 160), (40, 40, 200), -1)
        cv2.circle(frame, (275, 200), 26, (200, 110, 30), -1)
        cv2.imwrite(f"{frames}/f{i:03d}.png", frame)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-framerate",
            "10",
            "-i",
            f"{frames}/f%03d.png",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            path,
        ],
        check=True,
    )


video_project = "none"
try:
    import tempfile

    # Three clips, so the editor's video list has something to scroll through.
    up = c.post("/uploads").json()["upload_id"]
    for k, name in enumerate(("clip.mp4", "clip2.mp4", "clip3.mp4")):
        video_path = f"{tempfile.mkdtemp()}/{name}"
        clip(video_path, shade=220 - 15 * k)
        data = open(video_path, "rb").read()
        c.put(
            f"/uploads/{up}/chunks",
            files={"chunk": (name, data)},
            data={"file_id": f"v{k}", "chunk_index": 0},
        )
        c.post(
            f"/uploads/{up}/files",
            data={
                "file_id": f"v{k}",
                "filename": name,
                "total_chunks": 1,
                "checksum": hashlib.md5(data).hexdigest(),
            },
        )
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
except Exception as exc:  # noqa: BLE001 - ffmpeg may be absent; the image session still runs
    print(f"video project skipped: {exc}", flush=True)


# The W14b fields session: the pack-picks template on a clip with metadata.
fields_video = "none"
try:
    import json
    import tempfile

    up = c.post("/uploads").json()["upload_id"]
    video_path = f"{tempfile.mkdtemp()}/fields.mp4"
    clip(video_path, shade=210)
    data = open(video_path, "rb").read()
    c.put(
        f"/uploads/{up}/chunks",
        files={"chunk": ("fields.mp4", data)},
        data={"file_id": "fv", "chunk_index": 0},
    )
    c.post(
        f"/uploads/{up}/files",
        data={
            "file_id": "fv",
            "filename": "fields.mp4",
            "total_chunks": 1,
            "checksum": hashlib.md5(data).hexdigest(),
        },
    )
    meta = json.dumps({"fields.mp4": {"device": "TC52", "site": "Daytona"}}).encode()
    c.put(
        f"/uploads/{up}/chunks",
        files={"chunk": ("metadata.json", meta)},
        data={"file_id": "fm", "chunk_index": 0},
    )
    c.post(
        f"/uploads/{up}/files",
        data={
            "file_id": "fm",
            "filename": "metadata.json",
            "total_chunks": 1,
            "checksum": hashlib.md5(meta).hexdigest(),
        },
    )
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
except Exception as exc:  # noqa: BLE001 - ffmpeg may be absent; the fields session reports it
    print(f"fields video project skipped: {exc}", flush=True)


# The W5v session: video tracks, per-track and per-frame attributes, and video keypoints.
try:
    import tempfile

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
        video_path = f"{tempfile.mkdtemp()}/{name}"
        clip(video_path, shade=215)
        data = open(video_path, "rb").read()
        c.put(
            f"/uploads/{up}/chunks",
            files={"chunk": (name, data)},
            data={"file_id": "v", "chunk_index": 0},
        )
        c.post(
            f"/uploads/{up}/files",
            data={
                "file_id": "v",
                "filename": name,
                "total_chunks": 1,
                "checksum": hashlib.md5(data).hexdigest(),
            },
        )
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
except Exception as exc:  # noqa: BLE001 - ffmpeg may be absent; the other sessions still run
    print(f"video tracks project skipped: {exc}", flush=True)


# The yard's camera: 1.6 m up, tipped down by this much, a 60 degree lens.
YARD_PITCH_DEGREES = 15.0


def yard(seed: int) -> bytes:
    """A tiled floor in perspective up to a wall, so a monocular model has depth and a floor to find."""
    from PIL import ImageDraw as Draw

    width, height = 640, 480
    focal = width / 2 / np.tan(np.radians(30))
    pitch = np.radians(YARD_PITCH_DEGREES)
    columns, rows = np.meshgrid(np.arange(width), np.arange(height))
    rays = np.stack(
        [(columns - width / 2) / focal, (rows - height / 2) / focal, np.ones((height, width))], -1
    )
    up = np.array([0.0, -np.cos(pitch), -np.sin(pitch)])
    ahead = np.array([0.0, -np.sin(pitch), np.cos(pitch)])
    with np.errstate(divide="ignore"):
        floor = -1.6 / (rays @ up)
        wall = 9.0 / (rays @ ahead)
    on_floor = (floor > 0) & (floor < wall)
    hit = rays * floor[..., None]
    across, along = hit[..., 0], hit @ ahead
    tile = (np.floor(across / 0.6) + np.floor(along / 0.6)) % 2
    shade = np.clip(1.1 - floor / 20, 0.4, 1.0)[..., None]
    floor_rgb = np.where(tile[..., None] > 0, (200, 196, 186), (95, 92, 88)) * shade
    wall_rgb = np.array((176, 184, 196)) * (0.8 + 0.2 * rows[..., None] / height)
    pixels = np.where(on_floor[..., None], floor_rgb, wall_rgb).astype(np.uint8)
    img = Image.fromarray(pixels)
    d = Draw.Draw(img)
    d.rectangle((120, 200, 300, 330), fill=(180, 60, 50))
    d.rectangle((400, 240, 520, 320), fill=(50, 90, 180))
    b = io.BytesIO()
    img.save(b, format="PNG")
    return b.getvalue()


up = c.post("/uploads").json()["upload_id"]
for i in range(2):
    data = yard(i)
    c.put(
        f"/uploads/{up}/chunks",
        files={"chunk": (f"yard{i}.png", data)},
        data={"file_id": f"y{i}", "chunk_index": 0},
    )
    c.post(
        f"/uploads/{up}/files",
        data={
            "file_id": f"y{i}",
            "filename": f"yard{i}.png",
            "total_chunks": 1,
            "checksum": hashlib.md5(data).hexdigest(),
        },
    )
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
        points, colours = room(200_000, seed=i)
        data = ply_bytes(camera_scan(points) if i else points, colours)
        c.put(
            f"/uploads/{up}/chunks",
            files={"chunk": (f"room{i}.ply", data)},
            data={"file_id": f"r{i}", "chunk_index": 0},
        )
        c.post(
            f"/uploads/{up}/files",
            data={
                "file_id": f"r{i}",
                "filename": f"room{i}.ply",
                "total_chunks": 1,
                "checksum": hashlib.md5(data).hexdigest(),
            },
        )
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

# The scale session: E2E_LARGE=200000 grows a copy of the demo project to that many images.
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
    seed_large("Large", large)
    print(f"seeded Large with {large} images in {time.perf_counter() - started:.1f}s", flush=True)

# The OCR session: the Text recognition preset, two pictures, and sign0.png's
# lines -- one accepted annotation and two predictions (one sure, one unsure).
up = c.post("/uploads").json()["upload_id"]
c.post(f"/uploads/{up}/batch", files=[("files", (f"sign{i}.png", photo(40 + i))) for i in range(2)])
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
                    "text_meta": {
                        "language": "en",
                        "script": "printed",
                        "legibility": "legible",
                        "granularity": "line",
                    },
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
                    "text_meta": {
                        "language": "en",
                        "script": "printed",
                        "legibility": "legible",
                        "granularity": "line",
                        "confidence": 0.96,
                    },
                },
                {
                    "label": "text",
                    "bbox": [40, 90, 240, 26],
                    "text": "CONSTRUCTION",
                    "reading_order": 2,
                    "confidence": 0.62,
                    "origin": "model:rapidocr",
                    "text_meta": {
                        "language": "en",
                        "script": "printed",
                        "legibility": "legible",
                        "granularity": "line",
                        "confidence": 0.62,
                    },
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
