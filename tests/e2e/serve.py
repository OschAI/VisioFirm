"""Boot VisioFirm with seeded projects for the browser sessions."""

import hashlib
import io
import threading
import time

import httpx
import numpy as np
import uvicorn
from PIL import Image, ImageDraw

import visiofirm
from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

PORT = 8940
init_db()
# Three accounts: the annotator every session signs in as, plus the two the
# sharing session invites between.
for first, last, name in (
    ("Play", "Wright", "pwuser"),
    ("Mate", "Tester", "mate"),
    ("Out", "Sider", "outsider"),
):
    create_user(first, last, name, f"{name}@test.local", "pw-secret", "acme")
key = generate_api_key(get_user_by_username("pwuser").id)

app = visiofirm.create_app()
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


def clip(path: str) -> None:
    """A short H.264 clip. Chromium will not play OpenCV's mp4v fourcc."""
    import subprocess
    import tempfile

    import cv2

    frames = tempfile.mkdtemp()
    for i in range(20):
        frame = np.full((240, 320, 3), 220, dtype=np.uint8)
        cv2.rectangle(frame, (40 + i * 5, 60), (140 + i * 5, 160), (40, 40, 200), -1)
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

    video_path = f"{tempfile.mkdtemp()}/clip.mp4"
    clip(video_path)
    up = c.post("/uploads").json()["upload_id"]
    data = open(video_path, "rb").read()
    c.put(
        f"/uploads/{up}/chunks", files={"chunk": ("clip.mp4", data)}, data={"file_id": "v0", "chunk_index": 0}
    )
    c.post(
        f"/uploads/{up}/files",
        data={
            "file_id": "v0",
            "filename": "clip.mp4",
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
            "classes": ["box", "blob"],
            "upload_id": up,
            "target_fps": 5,
        },
    )
    video_project = v.json().get("name", "failed")
except Exception as exc:  # noqa: BLE001 - ffmpeg may be absent; the image session still runs
    print(f"video project skipped: {exc}", flush=True)


def yard(seed: int) -> bytes:
    """A scene with depth to it, so a monocular model has something to find."""
    from PIL import ImageDraw as Draw

    img = Image.new("RGB", (640, 480), (205, 208, 215))
    d = Draw.Draw(img)
    d.rectangle((0, 300, 640, 480), fill=(120, 124, 132))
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

print(
    f"READY project={r.json()['name']} images={r.json()['image_count']} "
    f"video={video_project} three_d={three_d} port={PORT}",
    flush=True,
)
try:
    while True:
        time.sleep(3600)
except KeyboardInterrupt:
    srv.should_exit = True
