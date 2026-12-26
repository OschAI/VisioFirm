"""The picture of a frame that a browser asks for when it has not the right one itself."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

import cv2
import httpx
import numpy as np
import pytest
from media_site import Bucket, Site, media_site
from numbered_clips import damaged, placed_at, steady, varying
from sqlalchemy import select, update

from visiofirm.api.v1 import videos
from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import video
from visiofirm.plugins import registry

E2E = Path(__file__).parent / "e2e"


@pytest.fixture(scope="module")
def site() -> Iterator[Site]:
    with media_site(f"pictures{uuid.uuid4().hex[:8]}") as there:
        yield there


def _open(site: Site, clip: Path) -> tuple[str, int]:
    """The address of a new project's only video, and how many frames it has."""
    name = f"Pictures{uuid.uuid4().hex[:8]}"
    site.sdk.create_project(name, setup_type="Video Detection", classes=["car"], files=[clip])
    [video] = site.api.get(f"/projects/{name}/videos").json()
    return f"/projects/{name}/videos/{video['id']}/frames", video["frame_count"]


def _square_on(image: np.ndarray) -> int:
    """The number that a clip of ``e2e`` shows, by where its red square is."""
    blue, _, red = (image[110, :, channel].astype(int) for channel in range(3))
    return round((int(np.argmax(red - blue > 80)) - 40) / 5)


@pytest.mark.parametrize(
    ("clip", "without", "count"),
    [
        ("open-groups.mp4", [], 30),
        ("never-there.mp4", [], 30),
        ("no-beginning.mp4", range(5), 20),
        # Four are lost, and those up to the next keyframe are decoded without them.
        ("damaged.mp4", range(12, 20), 40),
    ],
)
def test_the_pictures_that_a_browser_shows_wrongly_or_not_at_all(
    site: Site, clip: str, without: Sequence[int], count: int
) -> None:
    frames, there = _open(site, E2E / clip)
    assert there == count
    for number in range(count):
        answer = site.api.get(f"{frames}/{number}/picture")
        if number in without:
            assert answer.status_code == 400
            assert "/" not in answer.json()["detail"] and "path" not in answer.json()["context"]
            continue
        assert answer.headers["content-type"] == "image/jpeg"
        assert _square_on(cv2.imdecode(np.frombuffer(answer.content, np.uint8), 1)) == number


@pytest.mark.parametrize("name", ["no-beginning.mp4", "damaged-start.mp4"])
def test_the_page_hears_of_a_damaged_beginning(site: Site, name: str) -> None:
    told = site.api.get(_open(site, E2E / name)[0]).json()
    assert all(frame["beginning_is_damaged"] for frame in told)


@pytest.mark.parametrize("film", [steady, varying])
@pytest.mark.parametrize(("hole", "is_told"), [(None, False), (range(1), True), (range(20, 30), False)])
def test_only_a_beginning_is_told_of(tmp_path: Path, site: Site, film, hole, is_told: bool) -> None:
    clip = film(tmp_path / "clip.mp4")
    if hole is not None:
        damaged(clip, hole)
    assert site.api.get(_open(site, clip)[0]).json()[0]["beginning_is_damaged"] is is_told


@pytest.mark.parametrize("seconds", [2.5, -0.4])
def test_a_video_that_begins_late_or_is_trimmed_is_whole(tmp_path: Path, site: Site, seconds: float) -> None:
    clip = placed_at(steady(tmp_path / "clip.mp4"), seconds)
    assert not site.api.get(_open(site, clip)[0]).json()[0]["beginning_is_damaged"]


def test_the_clips_that_browsers_play_are_whole(site: Site) -> None:
    for name in (
        "clip.mp4",
        "clip.mkv",
        "late.mp4",
        "shifted.mp4",
        "pauses.mov",
        "pauses.mkv",
        "damaged.mp4",
    ):
        assert not site.api.get(_open(site, E2E / name)[0]).json()[0]["beginning_is_damaged"], name


def test_a_browser_keeps_a_picture_and_asks_whether_it_still_may(site: Site) -> None:
    frames, _ = _open(site, E2E / "clip.mp4")
    first = site.api.get(f"{frames}/3/picture")
    assert first.headers["cache-control"] == "private, no-cache"
    held = {"If-None-Match": first.headers["etag"]}
    again = site.api.get(f"{frames}/3/picture", headers=held)
    assert (again.status_code, again.content) == (304, b"")
    assert site.api.get(f"{frames}/4/picture", headers=held).status_code == 200
    assert httpx.get(f"{site.url}/api/v1{frames}/3/picture", headers=held).status_code == 401


@pytest.mark.parametrize(("number", "status"), [("-1", 422), ("20", 404), ("9" * 400, 404)])
def test_a_number_that_no_frame_has(site: Site, number: str, status: int) -> None:
    frames, _ = _open(site, E2E / "clip.mp4")
    assert site.api.get(f"{frames}/{number}/picture").status_code == status


def test_a_video_that_is_nowhere_any_more_is_not_found(site: Site, monkeypatch: pytest.MonkeyPatch) -> None:
    bucket = Bucket()
    monkeypatch.setattr(registry, "storage", bucket)
    frames, _ = _open(site, E2E / "clip.mp4")
    bucket.alone()
    assert site.api.get(f"{frames}/3/picture").status_code == 200
    bucket.loses("clip.mp4")
    lost = site.api.get(f"{frames}/3/picture")
    assert lost.status_code == 404 and "/" not in lost.json()["detail"]
    monkeypatch.setattr(registry, "storage", None)
    assert site.api.get(f"{frames}/3/picture").status_code == 404


@pytest.mark.parametrize(("clip", "is_damaged"), [("clip.mp4", False), ("no-beginning.mp4", True)])
def test_opening_a_video_fetches_no_file(
    site: Site, monkeypatch: pytest.MonkeyPatch, clip: str, is_damaged: bool
) -> None:
    bucket = Bucket()
    monkeypatch.setattr(registry, "storage", bucket)
    frames, _ = _open(site, E2E / clip)
    bucket.alone()
    bucket.fetched.clear()
    told = site.api.get(frames).json()
    assert (told[0]["beginning_is_damaged"], bucket.fetched) == (is_damaged, [])

    # One from before is fetched and measured once, and that is kept.
    with transaction() as conn:
        conn.execute(update(video).where(video.c.id == int(frames.split("/")[-2])).values(begins_at=None))
    for _ in range(2):
        bucket.alone()
        assert site.api.get(frames).json() == told
    assert bucket.fetched == [clip]


def test_a_file_that_was_replaced_has_other_pictures(site: Site) -> None:
    frames, _ = _open(site, E2E / "clip.mp4")
    first = site.api.get(f"{frames}/3/picture")
    with connection() as conn:
        path = Path(
            conn.execute(select(video.c.path).where(video.c.id == int(frames.split("/")[-2]))).scalar_one()
        )
    path.write_bytes((E2E / "varying.mp4").read_bytes())
    now = site.api.get(f"{frames}/3/picture", headers={"If-None-Match": first.headers["etag"]})
    assert now.status_code == 200 and now.headers["etag"] != first.headers["etag"]


def test_few_are_decoded_at_once_and_none_that_nobody_waits_for(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    frames, _ = _open(site, E2E / "clip.mp4")
    go_on, begun, most, lock = threading.Event(), [], [0, 0], threading.Lock()

    def decode(_clip: object, number: int, *_size: int, torn_too: bool) -> BytesIO:
        with lock:
            begun.append(number)
            most[0] += 1
            most[1] = max(most)
        assert go_on.wait(30)
        with lock:
            most[0] -= 1
        return BytesIO(b"a picture")

    monkeypatch.setattr(videos, "extract_frame_image", decode)

    def ask(number: int, timeout: float) -> int | None:
        try:
            return site.api.get(f"{frames}/{number}/picture", timeout=timeout).status_code
        except httpx.TimeoutException:
            return None

    with ThreadPoolExecutor(20) as pool:
        first = [pool.submit(ask, number, 30) for number in range(4)]
        until = time.monotonic() + 20
        while len(begun) < 4 and time.monotonic() < until:
            time.sleep(0.02)
        left = [pool.submit(ask, number, 0.5) for number in range(4, 12)]
        assert [one.result() for one in left] == [None] * 8
        waiting = pool.submit(ask, 15, 30)
        assert site.api.get("/me", timeout=5).status_code == 200
        go_on.set()
        assert [one.result() for one in (*first, waiting)] == [200] * 5
    assert most[1] == 4
    assert sorted(begun) == [0, 1, 2, 3, 15]
