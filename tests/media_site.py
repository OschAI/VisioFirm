"""A server whose media lives in a plugin's object storage, for the tests of what depends on it."""

from __future__ import annotations

import errno
import io
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

import cv2
import httpx
import numpy as np
from live_server import serving
from PIL import Image

import visiofirm
from visiofirm.accounts import tokens
from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.sdk import Client


class Bucket:
    """A storage that has what was uploaded to it."""

    def __init__(self) -> None:
        self.held: dict[str, bytes] = {}
        self.fetched: list[str] = []
        self.down = False
        self.full = False
        self.closed = False  # it could not be opened at the start
        self.keeps: dict[str, str] = {}  # what it refuses to delete, and why
        self.asked: list[list[str]] = []  # to delete, by call
        self.while_sending: Callable[[str], None] = lambda path: None

    def fetch_to(self, path: str, target: str) -> None:
        if self.down:
            raise ConnectionError("s3.internal refused")
        self.fetched.append(Path(path).name)
        if path not in self.held:
            raise FileNotFoundError(path)
        if self.full:
            raise OSError(errno.ENOSPC, "No space left on device")
        Path(target).write_bytes(self.held[path])

    def upload(self, path: str) -> None:
        sent = Path(path).read_bytes()  # it is open while it is sent, also when it is deleted meanwhile
        self.while_sending(path)
        if self.down:
            raise ConnectionError("s3.internal refused")
        self.held[path] = sent

    def delete_many(self, paths: Sequence[str]) -> dict[str, str]:
        if self.closed or (self.down and paths):
            raise ConnectionError("s3.internal refused")
        self.asked.append(list(paths))
        for path in set(paths) - self.keeps.keys():
            self.held.pop(path, None)
        return {path: self.keeps[path] for path in paths if path in self.keeps}

    def alone(self) -> None:
        """Every file is in the storage and none on this server."""
        for path in self.held:
            Path(path).unlink(missing_ok=True)

    def loses(self, name: str) -> None:
        for path in [path for path in self.held if Path(path).name == name]:
            Path(path).unlink(missing_ok=True)
            del self.held[path]


class Site:
    def __init__(self, url: str, token: str) -> None:
        self.api = httpx.Client(
            base_url=f"{url}/api/v1", headers={"Authorization": f"Bearer {token}"}, timeout=60
        )
        self.sdk = Client(url, api_key=token)
        self.url, self.token = url, token

    def export(self, project: str, **body: object) -> httpx.Response:
        return self.api.post(f"/projects/{project}/exports", json={"format": "COCO", **body})

    def job(self, job_id: str) -> dict:
        for _ in range(400):
            job = self.api.get(f"/jobs/{job_id}").json()
            if job["state"] in ("completed", "failed"):
                return job
            time.sleep(0.05)
        raise AssertionError(job)


def picture(shade: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (32, 24), (shade, 90, 30)).save(out, "PNG")
    return out.getvalue()


@contextmanager
def media_site(username: str) -> Iterator[Site]:
    init_db()
    create_user("Media", "Site", username, f"{username}@media.test", "pw", "m")
    token, _ = tokens.create(get_user_by_username(username).id, "media")
    with serving(visiofirm.create_app()) as url:
        yield Site(url, token)


def four_pictures(site: Site, name: str) -> str:
    """A project of three annotated pictures and one without annotations."""
    made = site.api.post("/projects", json={"name": name, "setup_type": "Bounding Box", "classes": ["a"]})
    assert made.status_code == 201, made.text
    files = [("files", (f"{key}.png", picture(20 * i), "image/png")) for i, key in enumerate("abcd")]
    assert site.api.post(f"/projects/{name}/images", files=files).json()["added"] == 4
    for key in "abc":
        body = {"annotations": [{"label": "a", "bbox": [2, 2, 10, 10]}]}
        assert site.api.put(f"/projects/{name}/images/{key}.png/annotations", json=body).status_code == 200
    return name


def film(path: Path, frames: int = 8) -> Path:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
    for shade in range(frames):
        writer.write(np.full((48, 64, 3), shade * 20, dtype=np.uint8))
    writer.release()
    return path
