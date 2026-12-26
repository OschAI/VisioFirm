"""Make a 1.6.1 install with a video whose frame rate varies and one whose does not, for ``test_old_videos.py``.

Run as ``generate.py`` says, which this shares its way of keeping an install with. It writes ``videos.zip``, whose
``expected.json`` has, for each video, the picture that every frame's boxes were drawn on. 1.6.1's page showed
frame ``n`` by going to ``(n + 0.5) / fps`` (``seek`` in its ``static/ts/main_video.ts``).
"""

from __future__ import annotations

import json
import sys
from bisect import bisect_right
from pathlib import Path

from fastapi.testclient import TestClient

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import numbered_clips as clips  # noqa: E402
from generate import PASSWORD, Install, archive  # noqa: E402

import visiofirm  # noqa: E402
from visiofirm.config import get_settings  # noqa: E402
from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db  # noqa: E402


def main() -> None:
    cache = get_settings().cache_dir.resolve()
    init_db()
    create_user("Ada", "Owner", "ada", "ada@test.local", PASSWORD, "Field Lab")
    key = generate_api_key(get_user_by_username("ada").id)
    made = {
        "steady.mp4": clips.steady(cache / "steady.mp4"),
        "varying.mp4": clips.varying(cache / "varying.mp4"),
    }
    times = {"steady.mp4": [n / clips.RATE for n in range(clips.FRAMES)], "varying.mp4": clips.TIMES}
    drawn_on = {}
    with TestClient(visiofirm.create_app()) as client:
        ask = Install(client, {"ada": key}).ask
        upload = ask("POST", "/uploads")["upload_id"]  # type: ignore[index]
        files = [("files", (name, path.read_bytes())) for name, path in made.items()]
        ask("POST", f"/uploads/{upload}/batch", files=files)
        ask(
            "POST",
            "/projects",
            json={
                "name": "Phone",
                "setup_type": "Video Segmentation",
                "classes": ["car"],
                "upload_id": upload,
            },
        )
        for video in ask("GET", "/projects/Phone/videos"):  # type: ignore[attr-defined]
            at = f"/projects/Phone/videos/{video['id']}/frames"
            shown = {}
            for number in (frame["frame_number"] for frame in ask("GET", at)):  # type: ignore[attr-defined]
                seconds = (number + 0.5) / video["fps"]
                shown[number] = bisect_right(times[video["name"]], seconds) - 1
                box = {"kind": "polygon", "label": "car", "segmentation": [4, 4, 24, 4, 24, 24]}
                ask("PUT", f"{at}/{number}/annotations", json={"annotations": [box]})
            drawn_on[video["name"]] = shown
    for path in made.values():
        path.unlink()
    archive(cache, json.dumps({"key": key, "drawn_on": drawn_on}, indent=1).encode(), "videos.zip")


if __name__ == "__main__":
    main()
