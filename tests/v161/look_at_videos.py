"""Start this version on the install of ``videos.zip`` and print which picture it takes for each frame."""

from __future__ import annotations

import io
import json
import re
import sys
import zipfile
from collections.abc import Sequence

from fastapi.testclient import TestClient
from numbered_clips import number_in, number_on

import visiofirm
from visiofirm.agent.tools.videos import frame_file
from visiofirm.config import get_settings
from visiofirm.db.repository import ProjectRepository
from visiofirm.services.media.frame_times import clip_of
from visiofirm.services.tracking.frames import opened


def main(key: str) -> None:
    with TestClient(visiofirm.create_app()) as client:  # starting up brings the database to date
        client.headers["Authorization"] = f"Bearer {key}"
        repo = ProjectRepository.open(get_settings().projects_dir / "Phone")
        kept = [_kept(repo)]
        looks = []
        for _ in ("not measured yet", "measured by the exports of the first look"):
            looks.append(_looked(client, repo))
            kept.append(_kept(repo))
    json.dump({"kept": kept, "looks": looks}, sys.stdout)


def _kept(repo: ProjectRepository) -> dict[str, list[Sequence[float] | None]]:
    """The times stored of the frames and of the pictures, by video."""
    found = {video.name: repo.videos.times(video.video_id) for video in repo.videos.all()}
    return {name: [times.of_frames, times.of_pictures] for name, times in found.items()}


def _looked(client: TestClient, repo: ProjectRepository) -> dict[str, dict[str, object]]:
    at = "/api/v1/projects/Phone"
    listed = {
        v["name"]: client.get(f"{at}/videos/{v['id']}/frames").json()
        for v in client.get(f"{at}/videos").json()
    }
    exported = {name: _exported(client, at, name) for name in listed}
    read = {video.name: _read(repo, video.video_id, len(listed[video.name])) for video in repo.videos.all()}
    return {"listed": listed, "exported": exported, "read": read}


def _exported(client: TestClient, at: str, video: str) -> dict[str, dict[int, int]]:
    """The pictures of the frames in each format that has them."""
    found = {}
    for fmt in ("COCO_SEG_VIDEO", "MASK_SEQUENCE", "MASK_VIDEO"):
        body = {"format": fmt, "videos": [video], "extract_frames": True}
        answer = client.post(f"{at}/exports", json=body)
        assert answer.is_success, answer.text
        with zipfile.ZipFile(io.BytesIO(answer.content)) as archive:
            pictures = {name: archive.read(name) for name in archive.namelist() if name.endswith(".jpg")}
        found[fmt] = {int(re.findall(r"\d+", name)[-1]): number_in(data) for name, data in pictures.items()}
    return found


def _read(repo: ProjectRepository, video_id: int, frames: int) -> dict[str, list[int]]:
    """As a tracker reads them from frame 13 on, and as an agent looks at each."""
    pictures = opened(clip_of(repo, repo.videos.get(video_id)), 13)
    tracked = [number_on(pictures.read()[1]) for _ in range(13, frames)]
    pictures.release()
    seen = [number_in(frame_file(repo, video_id, number).read_bytes()) for number in range(frames)]
    return {"tracked": tracked, "seen": seen}


if __name__ == "__main__":
    main(sys.argv[1])
