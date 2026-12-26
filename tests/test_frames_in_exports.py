"""An export names a picture by its place in the video's file, as every other program counts them."""

from __future__ import annotations

import json
import re
import shutil
import uuid
import zipfile
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path

import cv2
import pytest
from conftest import ensure_organisation
from numbered_clips import FRAMES, RATE, TIMES, damaged, number_in, placed_at, steady, varying

from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import timeline_item
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon, SetupType, VideoRecord
from visiofirm.exporter import VFExporter
from visiofirm.services.exports.archive import missing_in
from visiofirm.services.imports.project import import_annotations
from visiofirm.services.media.frame_times import FrameTimes, clip_of, measured_times
from visiofirm.services.media.frames_in_file import join_same_pictures
from visiofirm.services.media.probing import read_video

OLD_FRAMES = round((TIMES[-1] + 1 / RATE) * RATE)
# The picture of each frame as it was numbered before the times were stored.
PICTURE_OF = [bisect_right(TIMES, (n + 0.5) / RATE) - 1 for n in range(OLD_FRAMES)]
LAST = {picture: frame for frame, picture in enumerate(PICTURE_OF)}  # the later of two on one picture

PARQUET = pytest.param(
    "VISIOFIRM_PARQUET",
    marks=pytest.mark.skipif(find_spec("pyarrow") is None, reason="needs the parquet extra"),
)


def _project(root: Path, setup: SetupType = SetupType.VIDEO_DETECTION) -> ProjectRepository:
    folder = root / f"Places{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(folder, name=folder.name, setup_type=setup, org_id=ensure_organisation())
    made.classes.add(["car"])
    return made


def _new(repo: ProjectRepository, path: Path) -> VideoRecord:
    read = read_video(path)
    assert read is not None
    return _stored(repo, *read)


def _old(repo: ProjectRepository, path: Path) -> VideoRecord:
    """As it was added before the times of the pictures were stored."""
    read = read_video(path)
    assert read is not None
    return _stored(repo, replace(read[0], fps=RATE, frame_count=OLD_FRAMES), None)


def _stored(repo: ProjectRepository, record: VideoRecord, times: list[float] | None) -> VideoRecord:
    video_id = repo.videos.add(record, times)
    assert video_id is not None
    return repo.videos.get(video_id)


def _draw(
    repo: ProjectRepository,
    video: VideoRecord,
    frames: list[int],
    track: int | None = None,
    label: str = "car",
) -> None:
    """A box on each frame, as far from the left as the frame's number."""
    for number in frames:
        image_id = repo.videos.frame_image_id(video.video_id, number)
        shape = Polygon.from_flat([number, 5, number + 20, 5, number + 20, 25, number, 25])
        drawn = (
            Annotation(label, AnnotationKind.POLYGON, polygon=shape, track_id=track)
            if repo.project.info().setup_type is SetupType.VIDEO_SEGMENTATION
            else Annotation(label, AnnotationKind.RECT, box=BBox(number, 5, 20, 20), track_id=track)
        )
        repo.annotations.replace(
            image_id, [*repo.annotations.of_image(image_id), drawn], user_id=None, mark_reviewed=False
        )


def _exported(repo: ProjectRepository, folder: Path, fmt: str, **options: bool) -> tuple[Path, list[str]]:
    folder.mkdir()
    path = Path(VFExporter(project=repo, path=str(folder), format=fmt, **options).export())
    with zipfile.ZipFile(path) as archive:
        archive.extractall(folder)
    return folder, missing_in(path).names


def _boxes(repo: ProjectRepository) -> list[tuple[int, int]]:
    """The place of each box's picture in the file, and which box it is."""
    [video] = repo.videos.all()
    drawn = repo.videos.annotations(video.video_id)
    return [(number, int(a.box.x)) for number, held in drawn.items() for a in held if a.box is not None]


def test_the_boxes_of_an_old_video_are_on_their_pictures_after_an_export_and_an_import(
    tmp_path: Path,
) -> None:
    clip = varying(tmp_path / "phone.mp4")
    old, new = _project(tmp_path), _project(tmp_path)
    video = _old(old, clip)
    track = old.tracks.create(video.video_id, "car").track_id
    _draw(old, video, list(range(OLD_FRAMES)), track)
    out, said = _exported(old, tmp_path / "out", "CVAT_XML")

    xml = (out / "annotations/phone.xml").read_text()
    assert f"<stop_frame>{FRAMES - 1}</stop_frame>" in xml
    left_out = OLD_FRAMES - len(LAST)
    assert left_out > 0
    assert said == [
        f"phone.mp4: {left_out} objects of tracks that have another, of a later frame, on the same picture"
    ]

    _new(new, clip)
    import_annotations(new, out / "annotations")
    assert _boxes(new) == sorted(LAST.items())
    assert len(new.tracks.of_video(new.videos.all()[0].video_id)) == 1

    again = _project(tmp_path)  # and into one that has the video since long
    _old(again, clip)
    import_annotations(again, out / "annotations")
    assert [(PICTURE_OF[frame], box) for frame, box in _boxes(again)] == sorted(LAST.items())


@pytest.mark.parametrize("fmt", ["COCO_VIDEO", "MASK_SEQUENCE", "MASK_VIDEO"])
def test_the_files_of_an_old_videos_frames_have_the_places_of_their_pictures(
    tmp_path: Path, fmt: str
) -> None:
    repo = _project(tmp_path, SetupType.VIDEO_SEGMENTATION)
    _draw(repo, _old(repo, varying(tmp_path / "phone.mp4")), list(range(OLD_FRAMES)))
    out, said = _exported(repo, tmp_path / "out", fmt, extract_frames=True)
    pictures = {int(path.stem[-6:]): number_in(path.read_bytes()) for path in (out / "frames").iterdir()}
    assert pictures == {n: n for n in (range(FRAMES) if fmt == "MASK_VIDEO" else sorted(set(PICTURE_OF)))}
    assert said == []  # without a track every object is written
    if fmt == "COCO_VIDEO":
        coco = json.loads((out / "annotations/coco_video.json").read_text())
        places = {image["id"]: image["frame_index"] for image in coco["images"]}
        assert len(places) == len(coco["images"]) == len(set(PICTURE_OF))
        drawn = sorted((int(a["bbox"][0]), places[a["image_id"]]) for a in coco["annotations"])
        assert drawn == list(enumerate(PICTURE_OF))


@pytest.mark.parametrize("fmt", ["MASK_SEQUENCE", "MASK_VIDEO"])
@pytest.mark.parametrize("at", [0, 0.7, -0.51])
@pytest.mark.parametrize("make", [steady, varying])
def test_a_mask_is_at_the_place_of_the_picture_it_was_drawn_on(
    tmp_path: Path, make: Callable[[Path], Path], at: float, fmt: str
) -> None:
    """Also when the file's first picture is late, or some before it were cut off."""
    repo = _project(tmp_path, SetupType.VIDEO_SEGMENTATION)
    clip = make(tmp_path / "phone.mp4")
    video = _new(repo, placed_at(clip, at) if at else clip)
    frames = [0, 7, 20, video.frame_count - 1]
    _draw(repo, video, frames)
    out, said = _exported(repo, tmp_path / "out", fmt, extract_frames=True)
    assert said == []
    if fmt == "MASK_VIDEO":
        [film] = (out / "masks").rglob("*.mp4")
        capture = cv2.VideoCapture(str(film))
        masks = {n: capture.read()[1] for n in range(video.frame_count)}
        assert not capture.read()[0]
        capture.release()
    else:
        masks = {int(path.stem[-6:]): cv2.imread(str(path)) for path in out.rglob("masks/**/*.png")}
    # An object's number in a picture; white in a film, which holds a mask until the next.
    left = {n: int((mask.max(axis=(0, 2)) > mask.max() / 2).argmax()) for n, mask in masks.items()}
    held = [n for n in masks if fmt == "MASK_VIDEO" or n in frames]
    assert left == pytest.approx({n: max(f for f in frames if f <= n) for n in held}, abs=2)  # blurred edges
    pictures = {int(path.stem[-6:]): number_in(path.read_bytes()) for path in (out / "frames").iterdir()}
    first = round(-at * RATE + 0.49) if at < 0 else 0
    assert {n: pictures[n] for n in frames} == {n: first + n for n in frames}


def test_mot_and_the_whole_projects_file_have_them_too(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    video = _old(repo, varying(tmp_path / "phone.mp4"))
    _draw(repo, video, list(range(OLD_FRAMES)))
    with transaction() as conn:
        conn.execute(
            timeline_item.insert().values(
                video_id=video.video_id,
                task_id=repo.tasks.current().task_id,
                kind="segment",
                label="car",
                frame=21,
                end_frame=50,
            )
        )
    mot, _ = _exported(repo, tmp_path / "mot", "MOT")
    rows = re.findall(r"^(\d+), -1, (\d+)", (mot / "annotations/phone.mp4.txt").read_text(), re.M)
    assert sorted((int(box), int(place)) for place, box in rows) == [
        (box, place + 1) for box, place in enumerate(PICTURE_OF)
    ]

    whole, _ = _exported(repo, tmp_path / "whole", "VISIOFIRM_JSONL")
    record = json.loads((whole / "visiofirm.jsonl").read_text())
    assert record["frame_count"] == FRAMES
    objects = sorted((int(o["bbox"][0]), o["frame"], o["seconds"]) for o in record["objects"])
    assert objects == [(n, picture, round(LAST[picture] / RATE, 3)) for n, picture in enumerate(PICTURE_OF)]
    [span] = record["timeline"]
    assert (span["frame"], span["end_frame"]) == (PICTURE_OF[21], PICTURE_OF[50])
    assert (span["seconds"], span["end_seconds"]) == (0.7, round(50 / RATE, 3))


@pytest.mark.parametrize("fmt", ["VISIOFIRM_JSONL", PARQUET])
def test_two_tracks_of_a_class_stay_two_in_the_whole_projects_file(tmp_path: Path, fmt: str) -> None:
    repo = _project(tmp_path)
    video = _new(repo, steady(tmp_path / "phone.mp4"))
    first, second = (repo.tracks.create(video.video_id, "car", created_by=None).track_id for _ in range(2))
    _draw(repo, video, [2, 3, 4], first)
    _draw(repo, video, [3, 4, 5], second)
    _draw(repo, video, [6])
    whole, _ = _exported(repo, tmp_path / "whole", fmt)
    if fmt == "VISIOFIRM_JSONL":
        record = json.loads((whole / "visiofirm.jsonl").read_text())
    else:
        import pyarrow.parquet

        [record] = pyarrow.parquet.read_table(whole / "visiofirm.parquet").to_pylist()
    found = [(o["frame"], o.get("track_id")) for o in record["objects"]]
    assert sorted(found[:-1]) == sorted([(n, first) for n in (2, 3, 4)] + [(n, second) for n in (3, 4, 5)])
    assert found[-1] == (6, None)
    coco, _ = _exported(repo, tmp_path / "coco", "COCO_VIDEO")
    [labels] = coco.rglob("*.json")
    assert {a.get("track_id") for a in json.loads(labels.read_text())["annotations"]} == {first, second, None}


@pytest.mark.parametrize("fmt", ["VISIOFIRM_JSONL", PARQUET, "COCO_VIDEO"])
def test_each_object_has_the_values_of_its_track_with_its_own(tmp_path: Path, fmt: str) -> None:
    repo = _project(tmp_path)
    video = _new(repo, steady(tmp_path / "phone.mp4"))
    track = repo.tracks.create(video.video_id, "car", attributes='{"plate":"A 1","colour":"red"}').track_id
    own = {0: '{"pose":"left"}', 3: '{"pose":"right"}'}
    for number, values in own.items():
        boxes = [
            Annotation("car", AnnotationKind.RECT, box=BBox(5, 5, 9, 9), track_id=track, attributes=values),
            Annotation("car", AnnotationKind.RECT, box=BBox(25, 5, 9, 9)),
        ]
        image_id = repo.videos.frame_image_id(video.video_id, number)
        repo.annotations.replace(image_id, boxes, user_id=None)
    out, _ = _exported(repo, tmp_path / "out", fmt)
    if fmt == "COCO_VIDEO":
        [labels] = out.rglob("*.json")
        found = json.loads(labels.read_text())["annotations"]
    elif fmt == "VISIOFIRM_JSONL":
        found = json.loads((out / "visiofirm.jsonl").read_text())["objects"]
    else:
        import pyarrow.parquet

        [row] = pyarrow.parquet.read_table(out / "visiofirm.parquet").to_pylist()
        found = row["objects"]
    of_track = {"plate": "A 1", "colour": "red"}
    assert [a.get("attributes") or None for a in found] == [
        {**of_track, "pose": "left"},
        None,
        {**of_track, "pose": "right"},
        None,
    ]


def test_a_new_videos_seconds_are_those_of_its_pictures(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    _draw(repo, _new(repo, varying(tmp_path / "phone.mp4")), [5, 30, 59])
    whole, _ = _exported(repo, tmp_path / "whole", "VISIOFIRM_JSONL")
    objects = json.loads((whole / "visiofirm.jsonl").read_text())["objects"]
    assert [(o["frame"], o["seconds"]) for o in objects] == [(n, round(TIMES[n], 3)) for n in (5, 30, 59)]


def test_a_frame_and_the_place_of_its_picture_lead_to_each_other() -> None:
    old, in_file = FrameTimes(RATE), FrameTimes(RATE, TIMES)
    assert [old.place(frame, in_file) for frame in range(OLD_FRAMES)] == PICTURE_OF
    shown = sorted(set(PICTURE_OF))
    assert [old.frame_at(place, in_file) for place in shown] == [PICTURE_OF.index(place) for place in shown]


def test_of_three_frames_on_a_picture_the_latest_that_has_the_track_is_written() -> None:
    def box(left: int, track: int | None) -> Annotation:
        return Annotation("car", AnnotationKind.RECT, box=BBox(left, 0, 5, 5), track_id=track)

    held = {7: [box(7, 1), box(70, None)], 8: [box(8, 1)], 9: [box(9, 2)]}
    join_same_pictures("phone.mp4", held, {7: 9, 8: 9})
    assert held == {9: [box(9, 2), box(8, 1), box(70, None)]}


@pytest.mark.parametrize("fmt", ["CVAT_XML", "MOT", "COCO_VIDEO", "VISIOFIRM_JSONL"])
def test_boxes_past_the_end_are_named(tmp_path: Path, fmt: str) -> None:
    """The count of some files is a guess, and too high."""
    repo = _project(tmp_path)
    video = _old(repo, steady(tmp_path / "cut.mp4"))
    _draw(repo, video, [3, FRAMES - 1])
    assert _exported(repo, tmp_path / "whole", fmt)[1] == []
    _draw(repo, video, [FRAMES, FRAMES + 1, FRAMES + 9])
    assert _exported(repo, tmp_path / "out", fmt)[1] == [
        f"cut.mp4: pictures for frames {FRAMES} to {FRAMES + 9}, which are past its end"
    ]


@pytest.mark.parametrize(("hole", "named"), [(range(20, 30), "22"), (range(50, FRAMES), "")])
def test_a_damaged_picture_is_named_as_damaged(tmp_path: Path, hole: range, named: str) -> None:
    repo = _project(tmp_path)
    video = _old(repo, damaged(steady(tmp_path / "cut.mp4"), hole))
    _draw(repo, video, [3, 22, 40, 55, FRAMES + 2] if named else [3, 22, 52, 55, FRAMES + 2])
    out, said = _exported(repo, tmp_path / "out", "COCO_VIDEO", extract_frames=True)
    past = f"cut.mp4: pictures for frames {FRAMES + 2} to {FRAMES + 2}, which are past its end"
    pictures = sorted(int(path.stem[-6:]) for path in (out / "frames").iterdir())
    if named:
        assert said == [past, "frames/cut.mp4_000022.jpg: This frame of the video is damaged"]
        assert pictures == [3, 40, 55]
    else:
        assert said == ["cut.mp4: pictures for frames 52 to 55, which are damaged", past]
        assert pictures == [3, 22]


def test_an_import_names_the_boxes_past_the_end(tmp_path: Path) -> None:
    clip = steady(tmp_path / "cut.mp4")
    old, new = _project(tmp_path), _project(tmp_path)
    _draw(old, _old(old, clip), [3, FRAMES, FRAMES + 9])
    out, _ = _exported(old, tmp_path / "out", "CVAT_XML")
    _new(new, clip)
    rejected: list = []
    import_annotations(new, out / "annotations", rejected=rejected)
    assert _boxes(new) == [(3, 3)]
    assert [(r.filename, r.reason) for r in rejected] == [
        ("cut.xml", "imported without what cannot be stored: past the end of the video: 2")
    ]


def test_a_steady_video_is_numbered_as_before_also_when_its_file_is_gone(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    video = _old(repo, steady(tmp_path / "steady.mp4"))
    clip = clip_of(repo, video)
    assert measured_times(repo, video, clip) is clip.times
    _draw(repo, video, [4])
    Path(video.path).unlink()
    out, said = _exported(repo, tmp_path / "out", "VISIOFIRM_JSONL")
    assert json.loads((out / "visiofirm.jsonl").read_text())["objects"][0]["frame"] == 4
    assert said == []


@pytest.mark.parametrize(
    ("setup", "fmt", "listed"),
    [
        (SetupType.VIDEO_DETECTION, "CVAT_XML", r"<label>\s*<name>stranger</name>"),
        (SetupType.VIDEO_SEGMENTATION, "COCO_VIDEO", r'"name": "stranger"'),
    ],
)
def test_a_class_that_the_project_has_not_is_among_those_of_a_videos_file(
    tmp_path: Path, setup: SetupType, fmt: str, listed: str
) -> None:
    """A track and its shape keep the name that they were stored with."""
    repo = _project(tmp_path, setup)
    video = _new(repo, varying(tmp_path / "clip.mp4"))
    track = repo.tracks.create(video.video_id, "stranger").track_id
    _draw(repo, video, [1], track, label="stranger")
    out, _said = _exported(repo, tmp_path / "out", fmt)
    texts = [path.read_text() for path in out.rglob("*") if path.suffix in {".xml", ".json"}]
    assert any(re.search(listed, text) for text in texts)


def _two_phones(tmp_path: Path) -> ProjectRepository:
    repo = _project(tmp_path)
    clip = steady(tmp_path / "phone.mp4")
    _new(repo, Path(shutil.copy(clip, tmp_path / "phone.mov")))
    _new(repo, clip)
    return repo


def _of_cvat(repo: ProjectRepository, folder: Path, file: str, name: str | None) -> tuple[dict, list[str]]:
    """The boxes by video, and what is said, after the import of a box on frame 3."""
    told = "" if name is None else f"<meta><task><name>{name}</name></task></meta>"
    box = '<box frame="3" outside="0" occluded="0" xtl="1" ytl="1" xbr="9" ybr="9"/>'
    folder.mkdir()
    (folder / file).write_text(f'<annotations>{told}<track id="0" label="car">{box}</track></annotations>')
    rejected: list = []
    import_annotations(repo, folder, rejected=rejected)
    drawn = {video.name: len(repo.videos.rows(video.video_id)) for video in repo.videos.all()}
    return drawn, [one.reason for one in rejected]


@pytest.mark.parametrize(
    ("file", "name"),
    [("a.xml", "phone.mp4"), ("a.xml", "PHONE.MP4"), ("phone.mp4.xml", None), ("phone.mp4.xml", "phone")],
)
def test_a_cvat_file_goes_to_the_video_of_its_full_name(tmp_path: Path, file: str, name: str | None) -> None:
    drawn, said = _of_cvat(_two_phones(tmp_path), tmp_path / "in", file, name)
    assert (drawn, said) == ({"phone.mov": 0, "phone.mp4": 1}, [])


@pytest.mark.parametrize(("file", "name"), [("phone.xml", None), ("a.xml", "phone.avi")])
def test_a_cvat_file_that_fits_two_videos_is_put_on_none(tmp_path: Path, file: str, name: str | None) -> None:
    drawn, [said] = _of_cvat(_two_phones(tmp_path), tmp_path / "in", file, name)
    assert drawn == {"phone.mov": 0, "phone.mp4": 0}
    assert "more than one video of the project fits phone" in said and "phone.mov, phone.mp4" in said


def test_a_cvat_file_finds_the_only_video_of_its_name_but_for_the_ending(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    _new(repo, steady(tmp_path / "phone.mp4"))
    assert _of_cvat(repo, tmp_path / "in", "a.xml", "phone.avi") == ({"phone.mp4": 1}, [])
