"""A video whose first pictures are damaged: the others keep their numbers, and what is lost is said."""

from __future__ import annotations

import uuid
from bisect import bisect_right
from pathlib import Path

import pytest
from conftest import ensure_organisation
from media_site import media_site
from numbered_clips import FRAMES, HEIGHT, RATE, TIMES, WIDTH, damaged, number_in, number_on, steady, varying

from visiofirm.api.v1.videos import list_frames
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.services.media.frame_image import extract_frame_image
from visiofirm.services.media.frame_times import Clip, FrameTimes, Pictures, clip_of
from visiofirm.services.media.probing import read_video
from visiofirm.services.media.video_file import uneven_times

HOLES = [range(1), range(5), range(12)]
CLEAR = 16  # what comes right behind a hole is decoded without its beginning


def _seen(clip: Clip, first: int = 0) -> list[tuple[int, bool]]:
    """The number on each picture and whether it is damaged, to the end."""
    pictures, seen = Pictures(clip, first), []
    while (read := pictures.read())[0] and len(seen) < 2 * FRAMES:
        seen.append((number_on(read[1]), pictures.damaged))
    pictures.release()
    return seen


@pytest.mark.parametrize("hole", HOLES, ids=len)
def test_at_a_constant_rate_every_other_frame_has_its_own_picture(tmp_path: Path, hole: range) -> None:
    clip = Clip(str(damaged(steady(tmp_path / "steady.mp4"), hole)), FrameTimes(RATE))
    seen = _seen(clip)
    assert [lost for _, lost in seen] == [number in hole for number in range(FRAMES)]
    assert [number for number, _ in seen[CLEAR:]] == list(range(CLEAR, FRAMES))
    assert {number for number, lost in seen if lost} == {0}  # black
    for number in (CLEAR, 30, FRAMES - 1):  # and going there
        assert _seen(clip, number) == [(n, False) for n in range(number, FRAMES)]
        assert number_in(extract_frame_image(clip, number, WIDTH, HEIGHT).getvalue()) == number
    with pytest.raises(ValidationFailed, match="damaged"):
        extract_frame_image(clip, 0, WIDTH, HEIGHT)


@pytest.mark.parametrize("hole", HOLES, ids=len)
def test_the_pictures_of_a_varying_video_keep_their_times(tmp_path: Path, hole: range) -> None:
    path = damaged(varying(tmp_path / "phone.mp4"), hole)
    there = list(range(len(hole), FRAMES))
    assert uneven_times(str(path))[0] == pytest.approx([TIMES[n] for n in there], abs=1e-4)
    folder = tmp_path / f"Begin{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.VIDEO_DETECTION, org_id=ensure_organisation()
    )
    read = read_video(path)
    assert read is not None
    video_id = repo.videos.add(*read)
    assert video_id is not None
    repo.videos.register_frames(video_id)
    video = repo.videos.get(video_id)
    # On the page, which counts from where the file begins, and here.
    frames = list_frames(repo.folder, video_id, None, repo)
    assert [bisect_right(TIMES, frame.seek_to) - 1 for frame in frames] == there
    seen = [number for number, _ in _seen(clip_of(repo, video))[: len(there)]]
    known = [index for index, number in enumerate(there) if number >= CLEAR]
    assert [seen[index] for index in known] == [there[index] for index in known]
    assert video.fps == pytest.approx((len(there) - 1) / (TIMES[-1] - TIMES[there[0]]))


def test_a_beginning_in_h264_with_pictures_stored_out_of_order() -> None:
    """The first 5 of 40 as they are stored, before the keyframe at 10: a red square is at 40 + 5n on frame n."""
    path = Path(__file__).parent / "e2e/damaged-start.mp4"
    read = read_video(path)
    assert read is not None
    assert (read[0].frame_count, read[1]) == (40, [])
    pictures, left = Pictures(Clip(str(path), FrameTimes(read[0].fps))), []
    while (seen := pictures.read())[0]:
        left.append(None if pictures.damaged else int((seen[1][110, :, 2] > 150).argmax()))
    assert left[10:] == pytest.approx([40 + 5 * number for number in range(10, 40)], abs=1)
    assert left[:5] == [None] * 5


def test_a_varying_video_of_before_shows_nothing_in_its_damaged_beginning(tmp_path: Path) -> None:
    clip = Clip(str(damaged(varying(tmp_path / "phone.mp4"), range(12))), FrameTimes(RATE))
    pictures = Pictures(clip)
    told = [(pictures.read()[0], pictures.damaged) for _ in range(20)]
    assert told == [(True, number < 12) for number in range(20)]


@pytest.mark.parametrize(
    ("film", "hole", "reason"),
    [
        (steady, range(5), "its first 5 pictures are damaged and cannot be shown"),
        (steady, range(1), "its first picture is damaged and cannot be shown"),
        (varying, range(5), "5 of its 60 pictures are damaged and have no frame"),
        (varying, range(20, 30), "10 of its 60 pictures are damaged and have no frame"),
        (steady, range(FRAMES), "none of its pictures can be read here: they may show in the browser, but "),
        (varying, range(FRAMES), "none of its pictures can be read here: they may show in the browser, but "),
        (steady, None, None),
        (varying, None, None),
    ],
)
def test_an_upload_says_what_is_lost(tmp_path: Path, film, hole: range | None, reason: str | None) -> None:
    path = film(tmp_path / "clip.mp4")
    if hole is not None:
        damaged(path, hole)
    name = f"Said{uuid.uuid4().hex[:8]}"
    with media_site(f"said{uuid.uuid4().hex[:8]}") as site:
        upload = site.api.post("/uploads").json()["upload_id"]
        site.api.post(f"/uploads/{upload}/batch", files=[("files", ("clip.mp4", path.read_bytes()))])
        body = {"name": name, "setup_type": "Video Detection", "classes": ["car"], "upload_id": upload}
        made = site.api.post("/projects", json=body)
        assert made.status_code == 201, made.text
        said = [(one["filename"], one["reason"]) for one in made.json()["rejected"]]
        assert len(site.api.get(f"/projects/{name}/videos").json()) == 1
    if reason is None:
        assert said == []
    else:
        [(filename, told)] = said
        assert filename == "clip.mp4" and told.startswith(reason)
