"""Which picture a frame of a video is, where the rate is constant and where it varies, as in many videos of phones."""

from __future__ import annotations

import uuid
from bisect import bisect_right
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from unittest.mock import Mock

import cv2
import pytest
from conftest import ensure_organisation
from media_site import media_site
from numbered_clips import FRAMES, HEIGHT, RATE, TIMES, WIDTH, damaged, number_in, number_on, steady, varying

from visiofirm.accounts.access import project_root
from visiofirm.api.v1.videos import list_frames
from visiofirm.db.records import VideoTimes
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType, VideoRecord
from visiofirm.projects import VFProjects
from visiofirm.services.media import video_file as module
from visiofirm.services.media.frame_image import extract_frame_image
from visiofirm.services.media.frame_times import Clip, FrameTimes, Pictures, clip_of
from visiofirm.services.media.frames_in_file import frames_in_file
from visiofirm.services.media.probing import read_video
from visiofirm.services.media.video_file import is_even, uneven_times


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    folder = tmp_path / f"Times{uuid.uuid4().hex[:8]}"
    return ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.VIDEO_DETECTION, org_id=ensure_organisation()
    )


def _added(repo: ProjectRepository, path: Path) -> VideoRecord:
    read = read_video(path)
    assert read is not None
    video_id = repo.videos.add(*read)
    assert video_id is not None
    repo.videos.register_frames(video_id)
    return repo.videos.get(video_id)


def _numbers(clip: Clip, first: int = 0) -> list[int]:
    pictures = Pictures(clip, first)
    found = []
    while (image := pictures.read()[1]) is not None and len(found) < 2 * FRAMES:
        found.append(number_on(image))
    pictures.release()
    return found


def test_a_new_video_that_varies_has_a_frame_for_each_picture(
    repo: ProjectRepository, tmp_path: Path
) -> None:
    video = _added(repo, varying(tmp_path / "phone.mp4"))
    assert video.frame_count == FRAMES
    assert video.fps == pytest.approx((FRAMES - 1) / TIMES[-1])

    clip = clip_of(repo, video)
    for first in range(FRAMES):
        assert _numbers(clip, first)[: FRAMES - first] == list(range(first, FRAMES))
        assert number_in(extract_frame_image(clip, first, WIDTH, HEIGHT).getvalue()) == first

    frames = list_frames(repo.folder, video.video_id, None, repo)
    assert [frame.timestamp for frame in frames] == pytest.approx(TIMES, abs=1e-4)
    assert [bisect_right(TIMES, frame.seek_to) - 1 for frame in frames] == list(range(FRAMES))


def _uploaded(folder: Path) -> ProjectRepository:
    name = f"Up{uuid.uuid4().hex[:8]}"
    with media_site("frametimes") as site:
        site.sdk.create_project(
            name, setup_type="Video Detection", classes=["car"], files=[varying(folder / "phone.mp4")]
        )
    return ProjectRepository.open(project_root(name))


def _from_a_folder(folder: Path) -> ProjectRepository:
    data = folder / "data"
    data.mkdir()
    varying(data / "phone.mp4")
    name = f"Folder{uuid.uuid4().hex[:8]}"
    return VFProjects.new_project(
        ["car"], str(data), "Video Detection", name, projects_folder=str(folder / "made")
    )


@pytest.mark.parametrize("added", [_uploaded, _from_a_folder])
def test_every_way_in_keeps_the_times(tmp_path: Path, added: Callable[[Path], ProjectRepository]) -> None:
    repo = added(tmp_path)
    [video] = repo.videos.all()
    assert repo.videos.times(video.video_id).of_frames == pytest.approx(TIMES, abs=1e-4)
    assert len(repo.videos.frames(video.video_id)) == FRAMES


def test_a_video_is_measured_once(repo: ProjectRepository, tmp_path: Path, monkeypatch) -> None:
    video = _added(repo, varying(tmp_path / "phone.mp4"))
    monkeypatch.setattr(module, "VideoFile", None)
    monkeypatch.setattr(module, "stored_times", None)
    Path(video.path).unlink()
    frames = list_frames(repo.folder, video.video_id, None, repo)
    assert [frame.timestamp for frame in frames] == pytest.approx(TIMES, abs=1e-4)


def test_frames_deleted_and_made_again_keep_their_picture(repo: ProjectRepository, tmp_path: Path) -> None:
    from visiofirm.services.media.deletion import delete_images

    video = _added(repo, varying(tmp_path / "phone.mp4"))
    before = list_frames(repo.folder, video.video_id, None, repo)
    delete_images(repo, [repo.videos.frame_image_id(video.video_id, number) for number in (30, 31, 50)])
    repo.videos.frame_image_id(video.video_id, 30)
    kept = {
        frame.frame_number: frame.seek_to for frame in list_frames(repo.folder, video.video_id, None, repo)
    }
    assert kept == {
        frame.frame_number: frame.seek_to for frame in before if frame.frame_number not in (31, 50)
    }


def _near_the_start(places: list[int], rate: float = RATE) -> list[float]:
    """Where to go for these pictures: 20 ms in, or half of a shorter one."""
    ends = [*TIMES[1:], TIMES[-1] + 1 / rate]
    return [TIMES[place] + min((ends[place] - TIMES[place]) / 2, 0.02) for place in places]


def test_the_page_goes_to_the_beginning_of_a_picture(repo: ProjectRepository, tmp_path: Path) -> None:
    """Chromium shows the next one in the middle of a long picture that a keyframe follows."""
    video = _added(repo, varying(tmp_path / "phone.mp4"))
    frames = list_frames(repo.folder, video.video_id, None, repo)
    wanted = _near_the_start(list(range(FRAMES)), video.fps)
    assert [frame.seek_to for frame in frames] == pytest.approx(wanted, abs=1e-3)


def _of_before(repo: ProjectRepository, path: Path) -> VideoRecord:
    """A video that varies, added when the times of its pictures were not stored."""
    read = read_video(path)
    assert read is not None
    video_id = repo.videos.add(replace(read[0], fps=RATE, frame_count=round((TIMES[-1] + 1 / RATE) * RATE)))
    assert video_id is not None
    repo.videos.register_frames(video_id)
    return repo.videos.get(video_id)


@pytest.mark.parametrize("trimmed", [False, True])
def test_in_an_old_video_the_page_goes_to_the_picture_the_server_takes(
    repo: ProjectRepository, tmp_path: Path, monkeypatch, trimmed: bool
) -> None:
    video = _of_before(repo, varying(tmp_path / "phone.mp4"))
    if trimmed:  # the pictures cut off its beginning are still in its file, which counts from them
        stored = module.stored_times(video.path)
        early = replace(stored, times=[0.0, 0.1, *(seconds + 0.2 for seconds in stored.times)])
        monkeypatch.setattr(module, "stored_times", lambda path: early)
    frames = list_frames(repo.folder, video.video_id, None, repo)
    places = [bisect_right(TIMES, (frame.frame_number + 0.5) / RATE) - 1 for frame in frames]
    assert len(set(places)) < len(places)
    assert [frame.seek_to for frame in frames] == pytest.approx(_near_the_start(places), abs=1e-3)
    assert _numbers(clip_of(repo, video))[: len(places)] == places


def test_an_old_video_is_read_once_and_listed_without_its_file(
    repo: ProjectRepository, tmp_path: Path, monkeypatch
) -> None:
    video = _of_before(repo, varying(tmp_path / "phone.mp4"))
    read = list_frames(repo.folder, video.video_id, None, repo)
    with monkeypatch.context() as patched:
        patched.setattr(module, "stored_times", None)
        assert list_frames(repo.folder, video.video_id, None, repo) == read
    Path(video.path).unlink()
    frames = list_frames(repo.folder, video.video_id, None, repo)
    assert [frame.seek_to for frame in frames] == pytest.approx(
        [(frame.frame_number + 0.5) / RATE for frame in frames]
    )


def _kept(repo: ProjectRepository, video: VideoRecord) -> Sequence[float] | None:
    return repo.videos.times(video.video_id).of_pictures


def test_an_old_video_is_measured_when_an_export_or_import_needs_it(
    repo: ProjectRepository, tmp_path: Path, monkeypatch
) -> None:
    """Then its file is not read for that again, by any process, and every frame stays on its picture."""
    video = _of_before(repo, varying(tmp_path / "phone.mp4"))
    before = list_frames(repo.folder, video.video_id, None, repo)
    pictures = _numbers(clip_of(repo, video))
    assert _kept(repo, video) is None  # the page has looked at what is stored in the file only
    places = frames_in_file(repo, video, [f.frame_number for f in before])
    assert _kept(repo, video) == pytest.approx(TIMES, abs=1e-6)
    assert repo.videos.times(video.video_id).of_frames == []

    assert _numbers(clip_of(repo, video)) == pictures
    for name in ("stored_times", "uneven_times", "ends_at"):
        monkeypatch.setattr(module, name, None)
    after = list_frames(repo.folder, video.video_id, None, repo)
    assert [f.seek_to for f in after] == pytest.approx([f.seek_to for f in before], abs=1e-5)
    Path(video.path).unlink()
    again = frames_in_file(repo, video, [])
    assert [again.place(f.frame_number) for f in before] == [places.place(f.frame_number) for f in before]


def test_an_old_video_at_a_constant_rate_is_measured_when_it_is_opened(
    repo: ProjectRepository, tmp_path: Path
) -> None:
    read = read_video(steady(tmp_path / "steady.mp4"))
    assert read is not None
    video_id = repo.videos.add(read[0])
    assert video_id is not None
    video = repo.videos.get(video_id)
    assert _kept(repo, video) is None
    list_frames(repo.folder, video_id, None, repo)
    assert _kept(repo, video) == []


def test_times_that_are_kept_are_not_replaced_by_a_later_measuring(
    repo: ProjectRepository, tmp_path: Path
) -> None:
    """Two exports at once both measure: whoever has read the first answer goes on with it."""
    video = _of_before(repo, varying(tmp_path / "phone.mp4"))
    repo.videos.keep_picture_times(video.video_id, [0.0, 1.0])
    repo.videos.keep_picture_times(video.video_id, [0.0, 2.0])
    assert _kept(repo, video) == [0.0, 1.0]


def test_nobody_waits_for_the_times_to_be_kept(repo: ProjectRepository, tmp_path: Path) -> None:
    """Somebody holds the video, or on SQLite the database: it is measured again the next time."""
    video = _of_before(repo, varying(tmp_path / "phone.mp4"))
    with ThreadPoolExecutor(1) as other, repo.project_scope.changing() as conn:
        repo.project_scope.lock_videos(conn)
        found = other.submit(frames_in_file, repo, video, []).result(timeout=20)
        assert found.in_file.of_pictures == pytest.approx(TIMES, abs=1e-6)
    assert _kept(repo, video) is None
    frames_in_file(repo, video, [])
    assert _kept(repo, video) == pytest.approx(TIMES, abs=1e-6)


def test_at_a_constant_rate_nothing_is_stored(repo: ProjectRepository, tmp_path: Path) -> None:
    video = _added(repo, steady(tmp_path / "steady.mp4"))
    assert repo.videos.times(video.video_id) == VideoTimes([], [], None)
    assert _numbers(clip_of(repo, video)) == list(range(FRAMES))
    frames = list_frames(repo.folder, video.video_id, None, repo)
    assert [frame.timestamp for frame in frames] == [n / RATE for n in range(FRAMES)]
    assert [frame.seek_to for frame in frames] == pytest.approx([(n + 0.5) / RATE for n in range(FRAMES)])


def test_a_steady_video_ends_with_its_last_picture_and_a_varying_one_holds_it(tmp_path: Path) -> None:
    """An older version could count more frames than there are pictures: the page shows the last one on them."""
    even = Clip(str(steady(tmp_path / "steady.mp4")), FrameTimes(RATE))
    assert _numbers(even, FRAMES - 2) == [FRAMES - 2, FRAMES - 1]
    # At 60 a second the last picture, at second 3, has the frames from 180 on; 190 is past its usual length.
    odd = Clip(str(varying(tmp_path / "varying.mp4")), FrameTimes(60))
    assert set(_numbers(odd, 190)) == {FRAMES - 1}


@pytest.mark.parametrize("film", [steady, varying])
def test_the_pictures_are_counted_where_the_file_guesses(tmp_path: Path, monkeypatch, film) -> None:
    """As a Matroska file does that starts later than at 0: it takes its length times its rate."""

    opened = cv2.VideoCapture

    def guessing(*asked: object) -> Mock:
        capture = opened(*asked)
        guess = {cv2.CAP_PROP_FRAME_COUNT: 15}
        return Mock(wraps=capture, get=lambda what: capture.get(what) + guess.get(what, 0))

    path = film(tmp_path / "clip.mp4")
    monkeypatch.setattr(cv2, "VideoCapture", guessing)
    read = read_video(path)
    assert read is not None
    record, times = read
    assert record.frame_count == FRAMES
    assert record.duration == pytest.approx(FRAMES / record.fps)
    assert len(times) == (FRAMES if film is varying else 0)


@pytest.mark.parametrize("film", [steady, varying])
def test_the_times_count_from_the_first_picture(tmp_path: Path, monkeypatch, film) -> None:
    """Some files start at another second than 0; a browser and the times stored do not."""
    path = film(tmp_path / "clip.mp4")
    told = module._seconds
    monkeypatch.setattr(module, "_seconds", lambda capture: told(capture) + 2.5)
    times = uneven_times(str(path))[0]
    assert times == ([] if film is steady else pytest.approx(TIMES, abs=1e-4))
    clip = Clip(str(path), FrameTimes(RATE, times))
    for first in (0, 20, 40):
        assert _numbers(clip, first)[: FRAMES - first] == list(range(first, FRAMES))


def test_a_seek_that_lands_too_late_is_made_good(tmp_path: Path, monkeypatch) -> None:
    clip = Clip(str(varying(tmp_path / "varying.mp4")), FrameTimes(RATE, TIMES))
    seek = module.VideoFile.seek
    monkeypatch.setattr(
        module.VideoFile, "seek", lambda file, number, before: seek(file, number + 15, before)
    )
    assert _numbers(clip, 40)[: FRAMES - 40] == list(range(40, FRAMES))


def test_a_file_that_tells_no_times_goes_by_its_rate(tmp_path: Path, monkeypatch) -> None:
    path = steady(tmp_path / "steady.mp4")
    monkeypatch.setattr(module.VideoFile, "_told", lambda file: 0.0)
    for first in (0, 20):
        assert _numbers(Clip(str(path), FrameTimes(RATE)), first) == list(range(first, FRAMES))


def test_past_the_last_picture_the_times_go_on() -> None:
    times = FrameTimes(10, [0.0, 0.1, 0.5])
    assert [times.start(n) for n in range(5)] == pytest.approx([0.0, 0.1, 0.5, 0.6, 0.7])
    assert times.seek_to(2, times) == pytest.approx(0.52)


@pytest.mark.parametrize("minutes", [1, 17])
def test_what_counts_as_constant_never_shows_another_picture(minutes: int) -> None:
    """29.97 a second in steps of 1/600 s, as some phones write: 1.7 ms off, and not more at the end of 30,000."""
    fps = 30000 / 1001
    times = [round(n / fps * 600) / 600 for n in range(minutes * 1800)]
    assert is_even(times, fps)
    frames = FrameTimes(fps)
    assert all(shown < frames.middle(n) < following for n, (shown, following) in enumerate(pairwise(times)))
    drifting = [seconds * 1.00002 for seconds in times]
    assert is_even(drifting, fps) == (minutes == 1)  # 0.6 of a picture off at the end


def test_the_frames_after_a_damaged_part_are_counted() -> None:
    read = read_video(Path(__file__).parent / "e2e/damaged.mp4")
    assert read is not None
    assert (read[0].frame_count, read[1]) == (40, [])


HOLE = range(20, 30)
NOT_YET = 36  # a keyframe: what comes between is decoded without its beginning


def test_reading_goes_on_behind_a_damaged_part(tmp_path: Path) -> None:
    path = damaged(steady(tmp_path / "steady.mp4"), HOLE)
    assert uneven_times(str(path)) == ([], FRAMES)
    clip = Clip(str(path), FrameTimes(RATE))
    pictures = Pictures(clip)
    for number in range(FRAMES):
        read, image = pictures.read()
        assert (read, pictures.damaged) == (True, number in HOLE)
        if number not in range(HOLE.start, NOT_YET):
            assert number_on(image) == number
    assert pictures.read()[0] is False
    for number in (19, *HOLE, NOT_YET, 40, 59):  # and going there
        alone = Pictures(clip, number)
        assert (alone.read()[0], alone.damaged) == (True, number in HOLE)
        assert number in HOLE or number_on(alone._image) == number


def test_at_a_varying_rate_the_frames_are_the_pictures_that_can_be_read(
    repo: ProjectRepository, tmp_path: Path
) -> None:
    video = _added(repo, damaged(varying(tmp_path / "phone.mp4"), HOLE))
    there = [n for n in range(FRAMES) if n not in HOLE]
    assert repo.videos.times(video.video_id).of_frames == pytest.approx([TIMES[n] for n in there], abs=1e-4)
    frames = list_frames(repo.folder, video.video_id, None, repo)
    assert [bisect_right(TIMES, frame.seek_to) - 1 for frame in frames] == there
    numbers = _numbers(clip_of(repo, video))
    known = [index for index, number in enumerate(there) if number < HOLE.start or number >= NOT_YET]
    assert [numbers[index] for index in known] == [there[index] for index in known]


def test_a_file_broken_to_its_end_is_not_searched_on_and_on(tmp_path: Path, monkeypatch) -> None:
    path = str(damaged(steady(tmp_path / "steady.mp4"), range(5, FRAMES)))
    grabbed = []
    grab = module.VideoFile.grab
    monkeypatch.setattr(module.VideoFile, "grab", lambda file: grabbed.append(1) or grab(file))
    pictures = Pictures(Clip(path, FrameTimes(RATE)))
    told = [(pictures.read()[0], pictures.damaged) for _ in range(500)]
    assert told == [(True, n >= 5) for n in range(FRAMES)] + [(False, False)] * (500 - FRAMES)
    assert len(grabbed) < 2 * FRAMES


def test_an_even_file_is_not_decoded(tmp_path: Path, monkeypatch) -> None:
    path = steady(tmp_path / "steady.mp4")
    monkeypatch.setattr(module, "VideoFile", None)
    assert uneven_times(str(path)) == ([], FRAMES)
